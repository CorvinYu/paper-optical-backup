import argparse
from datetime import datetime, timedelta, timezone
import hashlib
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
from pathlib import Path
import secrets
import ssl
import sys
import threading
import time
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from PIL import Image

from paper_verifier import read_block, recover, restore_file

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'symbology-libs'))
import zxingcpp

SESSIONS = {}
LOCK = threading.Lock()
FORMAT = {name: getattr(zxingcpp.BarcodeFormat,name) for name in ('QRCode','DataMatrix','Aztec')}
ALL_FORMATS = FORMAT['QRCode'] | FORMAT['DataMatrix'] | FORMAT['Aztec']


def certificates(ip, reuse=False):
    directory = ROOT/'lan-tls'
    directory.mkdir(exist_ok=True)
    now = datetime.now(timezone.utc)
    chain, key = directory/'chain.pem', directory/'leaf-key.pem'
    ca_path = directory/'paper-scanner-ca.pem'
    if reuse and chain.is_file() and key.is_file() and ca_path.is_file():
        ca = x509.load_pem_x509_certificate(ca_path.read_bytes())
        leaf = x509.load_pem_x509_certificate(chain.read_bytes())
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if leaf.not_valid_after_utc>now and ipaddress.ip_address(ip) in names.get_values_for_type(x509.IPAddress):
            return chain,key,ca.public_bytes(serialization.Encoding.DER),ca.fingerprint(hashes.SHA256()).hex()
    ca_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Paper Scanner Temporary LAN CA')])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,ip)])

    def builder(subject, issuer, key):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=1)))

    ca = (builder(ca_name,ca_name,ca_key)
          .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True)
          .add_extension(x509.KeyUsage(False,False,False,False,False,True,True,False,False),critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),critical=False)
          .sign(ca_key,hashes.SHA256()))
    leaf = (builder(leaf_name,ca_name,leaf_key)
            .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]),critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),critical=False)
            .sign(ca_key,hashes.SHA256()))
    chain.write_bytes(leaf.public_bytes(serialization.Encoding.PEM)+ca.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    pem = ca.public_bytes(serialization.Encoding.PEM)
    ca_path.write_bytes(pem)
    return chain,key,ca.public_bytes(serialization.Encoding.DER),ca.fingerprint(hashes.SHA256()).hex()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body, content_type='text/plain; charset=utf-8', headers=None):
        self.send_response(status)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Permissions-Policy','camera=(self), microphone=()')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        for name,value in (headers or {}).items():
            self.send_header(name,value)
        self.end_headers()
        self.wfile.write(body)

    def json(self, status, value):
        self.send(status,json.dumps(value,ensure_ascii=False).encode(),'application/json; charset=utf-8')

    def session_id(self):
        jar=SimpleCookie()
        jar.load(self.headers.get('Cookie',''))
        cookie=jar.get('paper_scan')
        return cookie.value if cookie is not None else None

    def do_GET(self):
        path=urlsplit(self.path).path
        if not self.server.secure:
            if path=='/paper-scanner-ca.cer':
                self.send(200,self.server.ca,'application/pkix-cert',{'Content-Disposition':'attachment; filename="paper-scanner-ca.cer"'})
                return
            if path=='/' or path=='/setup':
                link=self.server.https_url
                page=(f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                      f'<title>安装临时扫描证书</title><h1>纸本实时扫描</h1><p>手机要先信任这次会话的局域网证书，浏览器才能启动相机。</p>'
                      f'<ol><li><a href="/paper-scanner-ca.cer">下载临时 CA 证书</a>。</li>'
                      f'<li>在安卓设置里搜索「安装证书」，选择「CA 证书」，再选刚下载的文件。</li>'
                      f'<li>回到浏览器，打开 <a href="{link}">{link}</a>，点击「开始扫描」并允许相机。</li></ol>'
                      f'<p>证书仅用于这次测试，结束后可在用户凭据里删除 Paper Scanner Temporary LAN CA。</p>'
                      f'<p>证书 SHA-256 <code>{self.server.fingerprint}</code></p></html>')
                self.send(200,page.encode(),'text/html; charset=utf-8')
                return
        elif path=='/':
            session=self.session_id()
            with LOCK:
                if session not in SESSIONS:
                    if len(SESSIONS)>=32:
                        SESSIONS.pop(next(iter(SESSIONS)))
                    session=secrets.token_urlsafe(22)
                    SESSIONS[session]={}
            self.send(200,(ROOT/'lan-scanner.html').read_bytes(),'text/html; charset=utf-8',
                      {'Set-Cookie':f'paper_scan={session}; Path=/; Secure; HttpOnly; SameSite=Strict'})
            return
        elif path in ('/scanner.js','/scanner.css'):
            source=ROOT/f'lan-{path[1:]}'
            mime='application/javascript' if path.endswith('.js') else 'text/css'
            self.send(200,source.read_bytes(),mime+'; charset=utf-8')
            return
        elif path.startswith('/recover/'):
            digest=path.removeprefix('/recover/')
            with LOCK:
                results=SESSIONS.get(self.session_id(),{})
                match=next(((key,dict(parts)) for key,parts in results.items() if key[0].hex()==digest),None)
            if match and len(match[1])>=match[0][1]:
                try:
                    result,extension=restore_file(recover(*match))
                except ValueError:
                    self.send(422,b'Integrity check failed')
                else:
                    # 通用文件名：不再固定成某本书的名字。
                    stem=f'recovered-{digest[:12]}'
                    mime='text/markdown; charset=utf-8' if extension=='.md' else 'application/octet-stream'
                    self.send(200,result,mime,{'Content-Disposition':f'attachment; filename="{stem}{extension}"','X-File-SHA256':hashlib.sha256(result).hexdigest()})
                return
        self.send(404,b'Not found')

    def do_POST(self):
        # 隧道模式下 Origin 是公开地址（https://paper.corvinyu.com），
        # 而回环直连时是 http://127.0.0.1:port。两者都放行，其余一律拒绝，
        # 防止任意网页跨站往本服务灌图。
        origin=self.headers.get('Origin')
        allowed=getattr(self.server,'allowed_origins',{self.server.https_url.rstrip('/')})
        if not self.server.secure or origin not in allowed:
            self.json(403,{'error':'连接来源无效'})
            return
        session=self.session_id()
        with LOCK:
            if session not in SESSIONS:
                self.json(403,{'error':'请刷新扫描页'})
                return
        route=urlsplit(self.path)
        if route.path=='/reset':
            with LOCK:
                SESSIONS[session]={}
            self.json(200,{})
            return
        if route.path!='/scan' or self.headers.get('Content-Type')!='image/jpeg':
            self.json(404,{'error':'请求格式错误'})
            return
        length=int(self.headers.get('Content-Length','0'))
        if not 0<length<=3_000_000:
            self.json(413,{'error':'画面体积超限'})
            return
        try:
            with Image.open(io.BytesIO(self.rfile.read(length))) as frame:
                if frame.width*frame.height>8_000_000:
                    raise ValueError('图像尺寸超限')
                mode=FORMAT.get(route.query,ALL_FORMATS)
                codes=zxingcpp.read_barcodes(frame.convert('L'),formats=mode,try_invert=False)
        except (OSError,ValueError):
            self.json(400,{'error':'无法解码此画面'})
            return
        hits=[]
        with LOCK:
            groups=SESSIONS.get(session)
            if groups is None:
                self.json(403,{'error':'请刷新扫描页'})
                return
            for code in codes:
                packet=code.bytes
                name=code.format.name
                block=read_block(packet)
                item={'key':hashlib.sha256(packet).hexdigest()[:20],'format':name,'bytes':len(packet)}
                if block:
                    key,index,part=block
                    if key in groups or len(groups)<12:
                        groups.setdefault(key,{})[index]=part
                        item['block']=index+1
                elif packet.startswith((b'https://',b'http://')) and len(packet)<500:
                    item['url']=packet.decode(errors='replace')
                hits.append(item)
            state=[{'id':key[0].hex(),'have':len(parts),'need':key[1],'total':key[2],
                    'missing':[i+1 for i in range(key[2]) if i not in parts]} for key,parts in groups.items()]
        self.json(200,{'hits':hits,'groups':state})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--ip',help='监听地址（局域网自签模式用，如 192.168.9.18）')
    parser.add_argument('--setup-port',type=int,default=8765)
    parser.add_argument('--scan-port',type=int,default=8766)
    parser.add_argument('--minutes',type=int,default=180,help='运行分钟数；0 表示常驻')
    parser.add_argument('--reuse-cert',action='store_true')
    parser.add_argument('--tunnel',action='store_true',
                        help='隧道模式：TLS 由 Cloudflare 终结，仅监听回环，公开地址由 --public-url 给出')
    parser.add_argument('--public-url',default=None,
                        help='隧道模式下的公开 HTTPS 地址，如 https://paper.corvinyu.com/')
    parser.add_argument('--bind',default='127.0.0.1',help='隧道模式的监听地址，默认回环')
    args=parser.parse_args()

    if args.tunnel:
        # 隧道模式：Cloudflare 已经提供 https，本机只跑明文 HTTP，
        # 不需要自签证书，也没有 3 分钟证书安装步骤。
        if not args.public_url:
            parser.error('隧道模式需要 --public-url，例如 https://paper.corvinyu.com/')
        url=args.public_url.rstrip('/')+'/'
        server=ThreadingHTTPServer((args.bind,args.scan_port),Handler)
        # secure=True 表示"页面已被 HTTPS 保护"，且 ca 为空表示无需装证书。
        # https_url 直接由 public_url 决定；Origin 校验会同时接受公开地址与回环地址。
        server.secure=True
        server.https_url=url
        server.ca=b''
        server.fingerprint=''
        server.allowed_origins={url.rstrip('/'),
                                f'http://{args.bind}:{args.scan_port}',
                                f'http://127.0.0.1:{args.scan_port}',
                                f'http://localhost:{args.scan_port}'}
        threading.Thread(target=server.serve_forever,daemon=True).start()
        print(f'Tunnel mode listening http://{args.bind}:{args.scan_port} | public {url}',flush=True)
        try:
            if args.minutes and args.minutes>0:
                time.sleep(args.minutes*60)
            else:
                threading.Event().wait()
        finally:
            server.shutdown()
            server.server_close()
        return

    if not args.ip:
        parser.error('局域网自签模式需要 --ip；若走 Cloudflare 隧道请加 --tunnel')
    chain,key,ca,fingerprint=certificates(args.ip,args.reuse_cert)
    setup=ThreadingHTTPServer((args.ip,args.setup_port),Handler)
    scanner=ThreadingHTTPServer((args.ip,args.scan_port),Handler)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(chain,key)
    scanner.socket=context.wrap_socket(scanner.socket,server_side=True)
    url=f'https://{args.ip}:{args.scan_port}/'
    for server,secure in ((setup,False),(scanner,True)):
        server.secure,server.https_url,server.ca,server.fingerprint=secure,url,ca,fingerprint
        server.allowed_origins={url.rstrip('/')}
        threading.Thread(target=server.serve_forever,daemon=True).start()
    print(f'Setup http://{args.ip}:{args.setup_port}/ | Scan {url} | CA {fingerprint}',flush=True)
    try:
        time.sleep(args.minutes*60)
    finally:
        for server in (setup,scanner):
            server.shutdown()
            server.server_close()
        key.unlink(missing_ok=True)


if __name__=='__main__':
    main()
