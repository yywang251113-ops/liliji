#!/usr/bin/env python3
# 哩哩机 仓库接口（独立小服务，不碰原来 8080 的程序）。只用标准库。
# 运行：python3 repo_server.py   端口 8090，数据在 ~/liliji-repo
import json, os, time, uuid, threading, re, hashlib, secrets, random, smtplib, ssl
from email.mime.text import MIMEText
from email.header import Header
from email.utils import formataddr
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

PORT = int(os.environ.get('REPO_PORT', '8090'))
ROOT = os.path.expanduser(os.environ.get('REPO_DIR', '~/liliji-repo'))
MAXB = 2 * 1024 * 1024 * 1024
KINDS = {'char', 'wb', 'thought', 'list', 'bubble', 'frame', 'desk', 'stk', 'font', 'css', 'app', 'file'}
os.makedirs(os.path.join(ROOT, 'data'), exist_ok=True)
IDX = os.path.join(ROOT, 'index.json')
LOCK = threading.Lock()

def load():
    try:
        with open(IDX, encoding='utf-8') as f: return json.load(f)
    except Exception: return {'works': {}}

DB = load()

def save():
    tmp = IDX + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(DB, f, ensure_ascii=False)
    os.replace(tmp, IDX)

# ---------- 12-22 QQ 号账号：验证码发到 QQ号@qq.com，之后用 QQ号 + 自设密码登录 ----------
ACC = os.path.join(ROOT, 'accounts.json')
MAILCFG = os.path.join(ROOT, 'mail.json')   # {"host":"smtp.qq.com","port":465,"user":"发信邮箱","pass":"授权码","name":"Liloo"}
QQRE = re.compile(r'^[1-9][0-9]{4,11}$')
def aload():
    try:
        with open(ACC, encoding='utf-8') as f: a = json.load(f)
    except Exception: a = {}
    a.setdefault('users', {}); a.setdefault('tok', {}); return a
AC = aload(); CODES = {}; IPLOG = {}
def asave():
    tmp = ACC + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f: json.dump(AC, f, ensure_ascii=False)
    os.replace(tmp, ACC)
def phash(pwd, salt): return hashlib.pbkdf2_hmac('sha256', pwd.encode('utf-8'), bytes.fromhex(salt), 120000).hex()
def newtok(qq):
    t = secrets.token_hex(24); AC['tok'][t] = {'qq': qq, 'ts': int(time.time())}; return t
def tokqq(t):
    x = AC['tok'].get(str(t or ''))
    return x['qq'] if x and x['qq'] in AC['users'] else ''
def acc_out(qq, tok=None):
    u = AC['users'][qq]; o = {'qq': qq, 'nick': u.get('nick') or qq, 'uid': 'qq' + qq}
    if tok: o['tok'] = tok
    return o
def mergeuid(old, new):
    if not old or old.startswith('qq') or old == new: return
    for w in DB['works'].values():
        if w['uid'] == old: w['uid'] = new
        w['likes'] = list(dict.fromkeys([new if x == old else x for x in w['likes']]))
        for c in w['cm']:
            if c['uid'] == old: c['uid'] = new
            c['likes'] = list(dict.fromkeys([new if x == old else x for x in c['likes']]))
    save()
def sendmail(qq, code):
    with open(MAILCFG, encoding='utf-8') as f: m = json.load(f)
    msg = MIMEText('你的 Liloo 验证码是 ' + code + '，10 分钟内有效。不是你本人操作请忽略。', 'plain', 'utf-8')
    msg['Subject'] = Header('Liloo 验证码 ' + code, 'utf-8')
    msg['From'] = formataddr((str(Header(m.get('name', 'Liloo'), 'utf-8')), m['user'])); msg['To'] = qq + '@qq.com'
    with smtplib.SMTP_SSL(m.get('host', 'smtp.qq.com'), int(m.get('port', 465)), context=ssl.create_default_context(), timeout=20) as s:
        s.login(m['user'], m['pass']); s.sendmail(m['user'], [qq + '@qq.com'], msg.as_string())
# ---------- 12-23 角色写信：只发到登录账号自己的 QQ 邮箱，每个账号每天最多 MAILMAX 封 ----------
from email.mime.multipart import MIMEMultipart
import html as _html
MAILMAX = 10; MAILLOG = {}
def letterhtml(name, subject, body):
    e = _html.escape
    paras = ''.join('<p style="margin:0 0 14px;line-height:1.9">' + e(x) + '</p>' for x in body.split('\n') if x.strip())
    return ('<div style="background:#ececec;padding:28px 12px;font-family:-apple-system,PingFang SC,Microsoft YaHei,sans-serif">'
            '<div style="max-width:520px;margin:0 auto;background:#fff;border-radius:22px;padding:30px 26px;color:#1c1c1e">'
            '<div style="display:flex;align-items:center;gap:12px;margin-bottom:22px">'
            '<div style="width:44px;height:44px;border-radius:50%;background:#1c1c1e;color:#fff;font-weight:700;font-size:18px;text-align:center;line-height:44px">' + e(name[:1]) + '</div>'
            '<div><div style="font-weight:700;font-size:16px">' + e(name) + '</div><div style="font-size:13px">' + e(subject) + '</div></div></div>'
            + paras +
            '<p style="margin:22px 0 0;text-align:right;font-weight:700">' + e(name) + '</p></div>'
            '<div style="text-align:center;font-size:12px;color:#888;margin-top:14px">来自 Liloo 小手机</div></div>')
def sendletter(qq, name, subject, body):
    with open(MAILCFG, encoding='utf-8') as f: m = json.load(f)
    msg = MIMEMultipart('alternative')
    msg['Subject'] = Header(subject, 'utf-8')
    msg['From'] = formataddr((str(Header(name + '（Liloo）', 'utf-8')), m['user'])); msg['To'] = qq + '@qq.com'
    msg.attach(MIMEText(body + '\n\n—— ' + name, 'plain', 'utf-8')); msg.attach(MIMEText(letterhtml(name, subject, body), 'html', 'utf-8'))
    with smtplib.SMTP_SSL(m.get('host', 'smtp.qq.com'), int(m.get('port', 465)), context=ssl.create_default_context(), timeout=20) as s:
        s.login(m['user'], m['pass']); s.sendmail(m['user'], [qq + '@qq.com'], msg.as_string())
def mailsend(j):
    with LOCK: qq = tokqq(j.get('tok'))
    if not qq: return 401, {'ok': False, 'err': '请重新登录'}
    name = str(j.get('name', '')).strip()[:20]; subject = str(j.get('subject', '')).strip()[:60]; body = str(j.get('body', '')).strip()[:5000]
    if not name or not body: return 400, {'ok': False, 'err': '信是空的'}
    day = time.strftime('%Y-%m-%d'); k = qq + '|' + day
    with LOCK:
        for x in [x for x in MAILLOG if not x.endswith(day)]: MAILLOG.pop(x, None)
        if MAILLOG.get(k, 0) >= MAILMAX: return 429, {'ok': False, 'err': '今天的信寄太多了，明天再写'}
        MAILLOG[k] = MAILLOG.get(k, 0) + 1
    try: sendletter(qq, name, subject or (name + '给你写了一封信'), body)
    except FileNotFoundError:
        with LOCK: MAILLOG[k] -= 1
        return 500, {'ok': False, 'err': '服务器还没配发信邮箱'}
    except Exception:
        with LOCK: MAILLOG[k] -= 1
        return 500, {'ok': False, 'err': '信没寄出去'}
    return 200, {'ok': True, 'left': MAILMAX - MAILLOG.get(k, 0)}
def checkcode(qq, code):
    c = CODES.get(qq)
    if not c or time.time() > c['exp']: return '验证码过期了，重新发一个'
    c['n'] += 1
    if c['n'] > 5: CODES.pop(qq, None); return '错太多次，重新发一个'
    if str(code).strip() != c['code']: return '验证码不对'
    CODES.pop(qq, None); return ''
def acct(h, p, j):
    qq = str(j.get('qq', '')).strip(); ip = h.client_address[0]
    if p == '/acct/code':
        if not QQRE.match(qq): return 400, {'ok': False, 'err': 'QQ 号不对'}
        purpose = j.get('for', 'reg')
        if purpose == 'reg' and qq in AC['users']: return 400, {'ok': False, 'err': '这个 QQ 已经注册了，直接登录'}
        if purpose == 'reset' and qq not in AC['users']: return 400, {'ok': False, 'err': '这个 QQ 还没注册'}
        now = time.time(); c = CODES.get(qq)
        if c and now - c['sent'] < 60: return 429, {'ok': False, 'err': '一分钟后再发'}
        lg = [t for t in IPLOG.get(ip, []) if now - t < 3600]
        if len(lg) >= 10: return 429, {'ok': False, 'err': '发太多了，过一会再试'}
        code = '%06d' % random.SystemRandom().randint(0, 999999)
        try: sendmail(qq, code)
        except FileNotFoundError: return 500, {'ok': False, 'err': '服务器还没配发信邮箱'}
        except Exception: return 500, {'ok': False, 'err': '验证码没发出去'}
        CODES[qq] = {'code': code, 'exp': now + 600, 'sent': now, 'n': 0}; lg.append(now); IPLOG[ip] = lg
        return 200, {'ok': True}
    if p == '/acct/reg':
        pwd = str(j.get('pwd', ''))
        if not QQRE.match(qq): return 400, {'ok': False, 'err': 'QQ 号不对'}
        if qq in AC['users']: return 400, {'ok': False, 'err': '这个 QQ 已经注册了'}
        if len(pwd) < 6: return 400, {'ok': False, 'err': '密码至少 6 位'}
        e = checkcode(qq, j.get('code', ''))
        if e: return 400, {'ok': False, 'err': e}
        salt = secrets.token_hex(16)
        AC['users'][qq] = {'salt': salt, 'hash': phash(pwd, salt), 'nick': str(j.get('nick', '')).strip()[:20] or qq, 'ts': int(time.time())}
        t = newtok(qq); asave(); mergeuid(str(j.get('olduid', ''))[:64], 'qq' + qq)
        return 200, {'ok': True, 'acct': acc_out(qq, t)}
    if p == '/acct/login':
        u = AC['users'].get(qq)
        if not u or phash(str(j.get('pwd', '')), u['salt']) != u['hash']: return 400, {'ok': False, 'err': 'QQ 号或密码不对'}
        t = newtok(qq); asave(); mergeuid(str(j.get('olduid', ''))[:64], 'qq' + qq)
        return 200, {'ok': True, 'acct': acc_out(qq, t)}
    if p == '/acct/reset':
        pwd = str(j.get('pwd', ''))
        if qq not in AC['users']: return 400, {'ok': False, 'err': '这个 QQ 还没注册'}
        if len(pwd) < 6: return 400, {'ok': False, 'err': '密码至少 6 位'}
        e = checkcode(qq, j.get('code', ''))
        if e: return 400, {'ok': False, 'err': e}
        u = AC['users'][qq]; u['salt'] = secrets.token_hex(16); u['hash'] = phash(pwd, u['salt'])
        AC['tok'] = {k: v for k, v in AC['tok'].items() if v['qq'] != qq}; t = newtok(qq); asave()
        return 200, {'ok': True, 'acct': acc_out(qq, t)}
    q2 = tokqq(j.get('tok'))
    if not q2: return 401, {'ok': False, 'err': '请重新登录'}
    if p == '/acct/me': return 200, {'ok': True, 'acct': acc_out(q2)}
    if p == '/acct/nick':
        AC['users'][q2]['nick'] = str(j.get('nick', '')).strip()[:20] or q2; asave(); return 200, {'ok': True, 'acct': acc_out(q2)}
    if p == '/acct/pwd':
        u = AC['users'][q2]; new = str(j.get('new', ''))
        if phash(str(j.get('old', '')), u['salt']) != u['hash']: return 400, {'ok': False, 'err': '旧密码不对'}
        if len(new) < 6: return 400, {'ok': False, 'err': '密码至少 6 位'}
        u['salt'] = secrets.token_hex(16); u['hash'] = phash(new, u['salt'])
        cur = str(j.get('tok')); AC['tok'] = {k: v for k, v in AC['tok'].items() if v['qq'] != q2 or k == cur}; asave()
        return 200, {'ok': True}
    if p == '/acct/logout':
        AC['tok'].pop(str(j.get('tok')), None); asave(); return 200, {'ok': True}
    return 404, {'ok': False}
def realuid(uid, tok):
    """有 tok 就用账号的 uid；冒充 qq 开头的 uid 不给过。"""
    q = tokqq(tok)
    if q: return 'qq' + q
    if str(uid).startswith('qq'): return None
    return uid

def pub(w, uid=''):
    return {'id': w['id'], 'kind': w['kind'], 'title': w['title'], 'desc': w.get('desc', ''), 'by': w['by'],
            'mine': bool(uid) and w['uid'] == uid, 'ts': w['ts'], 'likes': len(w['likes']), 'liked': uid in w['likes'],
            'imports': w['imports'], 'cover': w.get('cover', ''), 'fname': w.get('fname', ''), 'size': w.get('size', 0),
            'cm': [{'id': c['id'], 'by': c['by'], 'mine': bool(uid) and c['uid'] == uid, 'text': c['text'], 'ts': c['ts'],
                    'likes': len(c['likes']), 'liked': uid in c['likes'], 'reply': c.get('reply')} for c in w['cm']]}

class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def log_message(self, *a): pass
    def do_OPTIONS(self): self._send(200, {'ok': True})

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}; uid = realuid(q.get('uid', ''), q.get('tok')) or ''
        if u.path == '/repo/list':
            with LOCK: ws = [pub(w, uid) for w in DB['works'].values()]
            for w in ws: w['cm'] = len(w['cm'])
            ws.sort(key=lambda w: w['ts'], reverse=True)
            return self._send(200, {'ok': True, 'works': ws})
        if u.path == '/repo/get':
            w = DB['works'].get(q.get('id', ''))
            if not w: return self._send(404, {'ok': False, 'err': '作品不在了'})
            return self._send(200, {'ok': True, 'work': pub(w, uid)})
        if u.path == '/repo/file':
            w = DB['works'].get(q.get('id', ''))
            if not w: return self._send(404, {'ok': False, 'err': '作品不在了'})
            try:
                with open(os.path.join(ROOT, 'data', w['id'] + '.json'), encoding='utf-8') as f: data = json.load(f)
            except Exception: return self._send(500, {'ok': False, 'err': '文件丢了'})
            return self._send(200, {'ok': True, 'data': data})
        if u.path == '/repo/ping': return self._send(200, {'ok': True})
        self._send(404, {'ok': False})

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        if n > MAXB: return self._send(413, {'ok': False, 'err': '文件太大'})
        try: j = json.loads(self.rfile.read(n).decode('utf-8') or '{}')
        except Exception: return self._send(400, {'ok': False, 'err': '格式不对'})
        p = urlparse(self.path).path
        if p == '/acct/mail':
            code, obj = mailsend(j); return self._send(code, obj)
        if p.startswith('/acct/'):
            with LOCK: code, obj = acct(self, p, j)
            return self._send(code, obj)
        uid = realuid(str(j.get('uid', ''))[:64], j.get('tok'))
        if uid is None: return self._send(401, {'ok': False, 'err': '请重新登录'})
        if not uid: return self._send(400, {'ok': False, 'err': '缺少 uid'})
        with LOCK:
            if p == '/repo/post':
                k = j.get('kind'); t = str(j.get('title', '')).strip()[:30]
                if k not in KINDS or not t or j.get('data') is None: return self._send(400, {'ok': False, 'err': '缺内容'})
                wid = 'w' + uuid.uuid4().hex[:12]
                with open(os.path.join(ROOT, 'data', wid + '.json'), 'w', encoding='utf-8') as f: json.dump(j['data'], f, ensure_ascii=False)
                DB['works'][wid] = {'id': wid, 'kind': k, 'title': t, 'desc': str(j.get('desc', ''))[:200], 'by': str(j.get('by', '匿名'))[:20],
                                    'uid': uid, 'ts': int(time.time() * 1000), 'likes': [], 'imports': 0, 'cm': [],
                                    'cover': str(j.get('cover', ''))[:300000], 'fname': str(j.get('fname', ''))[:80], 'size': n}
                save(); return self._send(200, {'ok': True, 'id': wid})
            w = DB['works'].get(j.get('id', ''))
            if not w: return self._send(404, {'ok': False, 'err': '作品不在了'})
            if p == '/repo/like':
                if uid in w['likes']: w['likes'].remove(uid)
                else: w['likes'].append(uid)
            elif p == '/repo/import': w['imports'] += 1
            elif p == '/repo/del':
                if w['uid'] != uid: return self._send(403, {'ok': False, 'err': '只能删自己的'})
                del DB['works'][w['id']]
                try: os.remove(os.path.join(ROOT, 'data', w['id'] + '.json'))
                except Exception: pass
                save(); return self._send(200, {'ok': True})
            elif p == '/repo/comment':
                t = str(j.get('text', '')).strip()[:300]
                if not t: return self._send(400, {'ok': False, 'err': '没写内容'})
                rid = j.get('reply_to')
                if rid:
                    c = next((c for c in w['cm'] if c['id'] == rid), None)
                    if not c: return self._send(404, {'ok': False, 'err': '评论不在了'})
                    c['reply'] = {'by': str(j.get('by', '匿名'))[:20], 'text': t}
                else:
                    w['cm'].append({'id': 'c' + uuid.uuid4().hex[:10], 'uid': uid, 'by': str(j.get('by', '匿名'))[:20], 'text': t,
                                    'ts': int(time.time() * 1000), 'likes': []})
            elif p == '/repo/clike':
                c = next((c for c in w['cm'] if c['id'] == j.get('cid')), None)
                if not c: return self._send(404, {'ok': False})
                if uid in c['likes']: c['likes'].remove(uid)
                else: c['likes'].append(uid)
            elif p == '/repo/cdel':
                w['cm'] = [c for c in w['cm'] if not (c['id'] == j.get('cid') and c['uid'] == uid)]
            else: return self._send(404, {'ok': False})
            save(); return self._send(200, {'ok': True, 'work': pub(w, uid)})

if __name__ == '__main__':
    print('repo server on', PORT, ROOT)
    ThreadingHTTPServer(('0.0.0.0', PORT), H).serve_forever()
