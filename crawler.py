import json
import re
import time
import unicodedata
import urllib.error
import urllib.request
import urllib.robotparser
from collections import Counter, deque
from html.parser import HTMLParser
from urllib.parse import urljoin, urldefrag, urlparse, quote

UA = 'TCTSearchBot/1.0 (proyecto educativo)'
MAX_PAGES = 500
DELAY = 1.0
MAX_SECONDS = 900
MAX_BYTES = 1_000_000
SKIP_EXT = ('.jpg', '.jpeg', '.png', '.gif', '.svg', '.webp', '.pdf', '.zip',
            '.mp4', '.mp3', '.css', '.js', '.ico', '.xml', '.json')
STOP = set('de la el en y a los las del que se por un una con para es al lo como '
           'mas o su sus sin sobre entre este esta the of and to in is for on'.split())


class Pagina(HTMLParser):
    IGNORAR = ('script', 'style', 'noscript', 'nav', 'footer')

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titulo = ''
        self.desc = ''
        self.texto = []
        self.enlaces = []
        self._titulo = False
        self._ign = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'title':
            self._titulo = True
        elif tag in self.IGNORAR:
            self._ign += 1
        elif tag == 'a' and a.get('href'):
            self.enlaces.append(a['href'])
        elif tag == 'meta' and (a.get('name') or '').lower() == 'description':
            self.desc = a.get('content') or ''

    def handle_endtag(self, tag):
        if tag == 'title':
            self._titulo = False
        elif tag in self.IGNORAR:
            self._ign = max(0, self._ign - 1)

    def handle_data(self, d):
        if self._titulo:
            self.titulo += d
        elif not self._ign:
            self.texto.append(d)


robots = {}


def permitido(url):
    p = urlparse(url)
    host = p.scheme + '://' + p.netloc
    if host not in robots:
        rp = urllib.robotparser.RobotFileParser()
        cerrado = ['User-agent: *', 'Disallow: /']
        abierto = ['User-agent: *', 'Allow: /']
        try:
            req = urllib.request.Request(host + '/robots.txt', headers={'User-Agent': UA})
            with urllib.request.urlopen(req, timeout=10) as r:
                rp.parse(r.read().decode('utf-8', 'replace').splitlines())
        except urllib.error.HTTPError as e:
            rp.parse(cerrado if e.code in (401, 403) or e.code >= 500 else abierto)
        except Exception:
            rp.parse(cerrado)
        robots[host] = rp
    return robots[host].can_fetch(UA, url)


def descargar(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'text/html'})
    with urllib.request.urlopen(req, timeout=10) as r:
        if 'text/html' not in r.headers.get('Content-Type', ''):
            return None
        datos = r.read(MAX_BYTES)
        return datos.decode(r.headers.get_content_charset() or 'utf-8', errors='replace')


def normalizar(url):
    url, _ = urldefrag(url)
    p = urlparse(url)
    if p.scheme not in ('http', 'https') or p.query:
        return None
    if p.path.lower().endswith(SKIP_EXT):
        return None
    # páginas internas tipo Especial:, Archivo:, Categoría:... en cualquier tramo
    if any(':' in tramo for tramo in p.path.split('/')):
        return None
    # convierte tildes y eñes al formato que entiende internet (á -> %C3%A1)
    ruta = quote(p.path, safe="/%:@!$&'()*+,;=-._~")
    return p._replace(path=ruta).geturl()


def tokens(texto):
    t = unicodedata.normalize('NFD', texto.lower())
    t = ''.join(c for c in t if unicodedata.category(c) != 'Mn')
    return [w for w in re.findall(r'[a-z0-9]+', t) if len(w) > 1 and w not in STOP]


def rastrear():
    with open('seeds.txt', encoding='utf-8') as f:
        lineas = [l.strip() for l in f if l.strip() and not l.startswith('#')]
    semillas = [normalizar(s) or s for s in lineas]
    dominios = {urlparse(s).netloc for s in semillas}
    cola = deque(semillas)
    vistas = set(semillas)
    paginas = []
    inicio = time.time()

    while cola and len(paginas) < MAX_PAGES and time.time() - inicio < MAX_SECONDS:
        url = cola.popleft()
        if not permitido(url):
            continue
        html = None
        try:
            html = descargar(url)
        except Exception as e:
            print('Error', url, e)
        time.sleep(DELAY)
        if not html:
            continue

        pag = Pagina()
        try:
            pag.feed(html)
        except Exception:
            pass
        texto = ' '.join(' '.join(pag.texto).split())
        if len(texto) >= 50:
            paginas.append({'url': url, 'titulo': ' '.join(pag.titulo.split()),
                            'desc': ' '.join(pag.desc.split()), 'texto': texto[:20000]})
            print(len(paginas), url)

        for href in pag.enlaces:
            u = normalizar(urljoin(url, href))
            if u and u not in vistas and urlparse(u).netloc in dominios:
                vistas.add(u)
                cola.append(u)
    return paginas


def indexar(paginas):
    indice, largos, docs = {}, [], []
    for i, pg in enumerate(paginas):
        palabras = tokens(pg['titulo']) * 3 + tokens(pg['texto'])  # el título pesa más
        largos.append(len(palabras))
        for palabra, n in Counter(palabras).items():
            indice.setdefault(palabra, []).append([i, n])
        docs.append({'u': pg['url'], 't': pg['titulo'] or pg['url'],
                     's': (pg['desc'] or pg['texto'])[:220]})
    return {'docs': docs, 'index': indice, 'lens': largos,
            'avg': sum(largos) / max(1, len(largos))}


if __name__ == '__main__':
    paginas = rastrear()
    datos = indexar(paginas)
    with open('index.json', 'w', encoding='utf-8') as f:
        json.dump(datos, f, ensure_ascii=False, separators=(',', ':'))
    print('Páginas indexadas:', len(paginas), '| palabras distintas:', len(datos['index']))
