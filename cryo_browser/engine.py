"""Движок фильтров: разбирает правила в формате AdBlock Plus / uBlock (EasyList и др.).

Поддерживается:
  • сетевые правила: ||domain^, |http://…|, шаблоны со * и ^, регулярные /…/;
  • исключения @@, параметр $important;
  • параметры $third-party, $script, $image, $stylesheet, $xmlhttprequest, $subdocument,
    $media, $font, $object, $ping, $other, $document, $domain=a.com|~b.com и их отрицания;
  • косметические правила: ##селектор, домен##селектор, домен#@#селектор.
Всё, что движок не умеет (скриптлеты, redirect, removeparam, :has-text и т. п.), пропускается.
"""
import re
from collections import OrderedDict
from pathlib import Path

# Типы запросов (битовая маска)
SCRIPT, IMAGE, STYLE, OBJECT, XHR, SUBDOC, PING, MEDIA, FONT, OTHER, DOC, WS = (1 << i for i in range(12))
ALL_TYPES = SCRIPT | IMAGE | STYLE | OBJECT | XHR | SUBDOC | PING | MEDIA | FONT | OTHER | WS  # без DOC
TYPE_NAMES = {
    "script": SCRIPT, "image": IMAGE, "stylesheet": STYLE, "css": STYLE, "object": OBJECT,
    "xmlhttprequest": XHR, "xhr": XHR, "subdocument": SUBDOC, "frame": SUBDOC, "ping": PING,
    "media": MEDIA, "font": FONT, "other": OTHER, "document": DOC, "doc": DOC, "websocket": WS,
}
# Параметры, которые мы понимаем и игнорируем (не меняют смысл для блокировки)
HARMLESS_OPTS = {"all"}
# Только для исключений: отключают соответствующую защиту для сайта целиком
SITE_ALLOW_OPTS = {"document", "doc", "elemhide", "ehide", "generichide", "ghide", "specifichide", "shide"}

TOKEN_RE = re.compile(r"[a-z0-9%]+")
STOP_TOKENS = {"http", "https", "www", "com", "net", "org", "html", "htm", "js", "php", "png", "jpg",
               "gif", "css", "ru", "co", "io"}
BAD_PSEUDO = re.compile(
    r":(?:-abp-|has-text|contains|xpath|matches-|upward|nth-ancestor|remove|style|others|watch-attr|"
    r"min-text-length|if|if-not|-js-|matches-path)\b|\{|\}|<|>\s*\w+\s*<"
)
SIMPLE_ID = re.compile(r"^#[A-Za-z_][\w-]*$")
SIMPLE_CLASS = re.compile(r"^\.[A-Za-z_][\w-]*$")
MAX_GENERIC_COMPLEX = 2500
MAX_GENERIC_SIMPLE = 30000
SECOND_LEVEL = {"co", "com", "org", "net", "gov", "edu", "ac"}


def host_chain(host):
    """a.b.example.com → ['a.b.example.com', 'b.example.com', 'example.com', 'com']."""
    parts = host.split(".")
    return [".".join(parts[i:]) for i in range(len(parts))]


def site_of(host):
    """Грубое «регистрируемый домен» без списка публичных суффиксов."""
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if len(parts[-1]) == 2 and parts[-2] in SECOND_LEVEL and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def pattern_to_regex(pat):
    """ABP-шаблон → регулярное выражение (для строки URL в нижнем регистре)."""
    out = []
    i = 0
    if pat.startswith("||"):
        out.append(r"^[a-z][a-z0-9+.\-]*://(?:[^/?#]*\.)?")
        i = 2
    elif pat.startswith("|"):
        out.append("^")
        i = 1
    end_anchor = pat.endswith("|") and len(pat) > i
    body = pat[i:-1] if end_anchor else pat[i:]
    for ch in body:
        if ch == "*":
            out.append(".*")
        elif ch == "^":
            out.append(r"(?:[^a-z0-9_.%\-]|$)")
        else:
            out.append(re.escape(ch))
    if end_anchor:
        out.append("$")
    return "".join(out)


def literal_must(pat, regex):
    """Самая длинная подстрока, которая обязательно присутствует в подходящем URL (быстрая предпроверка)."""
    if regex:
        s = re.sub(r"\\.", " ", re.sub(r"\[[^\]]*\]", " ", pat)).lower()
        if "(" in s or "|" in s:
            return ""
        best = ""
        for m in re.finditer(r"[a-z0-9]{4,}", s):
            run = m.group()
            if s[m.end():m.end() + 1] in ("?", "*", "{"):
                run = run[:-1]  # последний символ может быть необязательным
            if len(run) > len(best):
                best = run
        return best if len(best) >= 4 else ""
    best = max(re.split(r"[*^|]", pat), key=len, default="")
    return best if len(best) >= 3 else ""


class Rule:
    __slots__ = ("pat", "regex", "types", "third", "inc", "exc", "important", "must", "_re", "_bad")

    def __init__(self, pat, regex, types, third, inc, exc, important):
        self.pat, self.regex = pat, regex
        self.types, self.third = types, third
        self.inc, self.exc, self.important = inc, exc, important
        self.must = literal_must(pat, regex)
        self._re, self._bad = None, False

    def matches(self, url, rtype, is_third, fp_chain):
        if not (self.types & rtype):
            return False
        if self.must and self.must not in url:
            return False
        if self.third is not None and self.third != is_third:
            return False
        if self.inc or self.exc:
            if self.inc and not any(h in self.inc for h in fp_chain):
                return False
            if self.exc and any(h in self.exc for h in fp_chain):
                return False
        if self._bad:
            return False
        if self._re is None:
            try:
                self._re = re.compile(self.pat, re.I) if self.regex else re.compile(pattern_to_regex(self.pat))
            except re.error:
                self._bad = True
                return False
        return self._re.search(url) is not None


def pick_token(pat):
    """Выбирает самый длинный «безопасный» токен шаблона для индекса (или '')."""
    s = pat
    start_anchored = s.startswith("|")
    if s.startswith("||"):
        s = s[2:]
    elif start_anchored:
        s = s[1:]
    end_anchored = s.endswith("|")
    if end_anchored:
        s = s[:-1]
    best, best_stop = "", ""
    for m in TOKEN_RE.finditer(s):
        a, b = m.start(), m.end()
        left_ok = (a > 0 and s[a - 1] != "*") or (a == 0 and start_anchored)
        right_ok = (b < len(s) and s[b] != "*") or (b == len(s) and end_anchored)
        tok = m.group()
        if not (left_ok and right_ok) or len(tok) < 3:
            continue
        if tok in STOP_TOKENS:
            if len(tok) > len(best_stop):
                best_stop = tok
        elif len(tok) > len(best):
            best = tok
    return best or best_stop


class _Index:
    def __init__(self):
        self.by_token = {}
        self.generic = []
        self.count = 0

    def add(self, rule):
        tok = "" if rule.regex else pick_token(rule.pat)
        if tok:
            self.by_token.setdefault(tok, []).append(rule)
        else:
            self.generic.append(rule)
        self.count += 1

    def find(self, url, toks, rtype, is_third, fp_chain):
        get = self.by_token.get
        for t in toks:
            lst = get(t)
            if lst:
                for r in lst:
                    if r.matches(url, rtype, is_third, fp_chain):
                        return r
        for r in self.generic:
            if r.matches(url, rtype, is_third, fp_chain):
                return r
        return None


class FilterEngine:
    def __init__(self):
        self.block_domains = set()  # правила вида ||host^ без параметров (быстрый путь)
        self.block = _Index()
        self.important = _Index()
        self.allow = _Index()
        self.allow_hosts = set()  # сайты, для которых правило @@…$document/$elemhide
        self.gen_ids, self.gen_classes = set(), set()
        self.gen_complex = []
        self.host_hide = {}  # домен → [(селектор, исключённые домены)]
        self.host_unhide = {}  # домен → {селекторы-исключения}
        self.generichide_hosts = set()
        self.elemhide_hosts = set()
        self.specifichide_hosts = set()
        self.lines = 0
        self.skipped = 0
        self._cos_cache = OrderedDict()
        self._generic_js = None

    # ---------- статистика ----------
    @property
    def network_rules(self):
        return len(self.block_domains) + self.block.count + self.important.count + self.allow.count

    @property
    def cosmetic_rules(self):
        return (len(self.gen_ids) + len(self.gen_classes) + len(self.gen_complex)
                + sum(len(v) for v in self.host_hide.values()))

    # ---------- разбор ----------
    def load_file(self, path):
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                self.add_line(line)

    def load_dir(self, folder):
        for p in sorted(Path(folder).glob("*.abp")):
            try:
                self.load_file(p)
            except OSError:
                pass

    def add_line(self, line):
        line = line.strip()
        if not line or line[0] in "![#" and not line.startswith("##"):
            return
        if "#?#" in line or "#$#" in line or "#%#" in line or "#@?#" in line or "#@$#" in line:
            self.skipped += 1  # процедурные фильтры и скриптлеты не поддерживаются
            return
        self.lines += 1
        try:
            if "##" in line or "#@#" in line:
                ok = self._add_cosmetic(line)
            else:
                ok = self._add_network(line)
        except Exception:  # одно плохое правило не должно ломать загрузку
            ok = False
        if not ok:
            self.skipped += 1

    def _add_network(self, line):
        exception = line.startswith("@@")
        if exception:
            line = line[2:]
        opts_s = ""
        if line.startswith("/") and "/$" in line:
            line, _, opts_s = line.rpartition("/$")
            line += "/"
        elif not (line.startswith("/") and line.endswith("/") and len(line) > 2):
            i = line.rfind("$")
            if i != -1:
                line, opts_s = line[:i], line[i + 1:]
        if not line:
            return False
        is_regex = line.startswith("/") and line.endswith("/") and len(line) > 2
        pat = line[1:-1] if is_regex else line.lower()

        types, neg_types, third, important = 0, 0, None, False
        inc, exc = set(), set()
        site_allow = False
        if opts_s:
            for o in opts_s.split(","):
                o = o.strip().lower()
                if not o:
                    continue
                neg = o.startswith("~")
                name = o[1:] if neg else o
                if name in TYPE_NAMES:
                    if neg:
                        neg_types |= TYPE_NAMES[name]
                    else:
                        types |= TYPE_NAMES[name]
                    if exception and not neg and name in SITE_ALLOW_OPTS:
                        site_allow = True
                elif name in ("third-party", "3p"):
                    third = not neg
                elif name in ("first-party", "1p"):
                    third = neg
                elif name == "important":
                    important = True
                elif name.startswith("domain="):
                    for d in name[7:].split("|"):
                        d = d.strip()
                        if not d or "*" in d or "/" in d:
                            continue
                        (exc if d.startswith("~") else inc).add(d.lstrip("~"))
                elif name in SITE_ALLOW_OPTS and exception:
                    site_allow = True
                elif name in HARMLESS_OPTS:
                    pass
                else:
                    return False  # неизвестный параметр (redirect, csp, removeparam…) — не поддерживаем
        if site_allow:
            if inc or exc:
                return False  # условные исключения для сайта не поддерживаем
            m = re.match(r"^\|\|([a-z0-9.\-]+)\^?$", pat)
            if not m:
                return False
            h = m.group(1)
            names = {o.strip().lower().lstrip("~") for o in opts_s.split(",")}
            if names & {"document", "doc"}:
                self.allow_hosts.add(h)  # страница целиком без блокировок
            if names & {"elemhide", "ehide"}:
                self.elemhide_hosts.add(h)  # никакого скрытия блоков
            if names & {"generichide", "ghide"}:
                self.generichide_hosts.add(h)  # без общих правил скрытия
            if names & {"specifichide", "shide"}:
                self.specifichide_hosts.add(h)  # без правил скрытия для этого сайта
            return True
        mask = (types or ALL_TYPES) & ~neg_types
        if not mask:
            return False
        # Блокировать только документы мы не умеем осмысленно — пропускаем.
        if mask == DOC:
            return False
        if is_regex and len(pat) < 4:
            return False

        # Быстрый путь: ||host^ без параметров
        if (not exception and not is_regex and not opts_s):
            m = re.match(r"^\|\|([a-z0-9][a-z0-9.\-]*\.[a-z0-9\-]+)\^?$", pat)
            if m:
                self.block_domains.add(m.group(1))
                return True
        if not is_regex and len(pat.strip("*|^")) < 3 and not inc:
            return False  # слишком общее правило вроде "*" — опасно
        rule = Rule(pat, is_regex, mask, third, frozenset(inc), frozenset(exc), important)
        if exception:
            self.allow.add(rule)
        elif important:
            self.important.add(rule)
        else:
            self.block.add(rule)
        return True

    def _add_cosmetic(self, line):
        idx = line.find("#@#")
        unhide = idx != -1
        if not unhide:
            idx = line.find("##")
        domains_s, sel = line[:idx], line[idx + 3:] if unhide else line[idx + 2:]
        sel = sel.strip()
        if not sel or sel.startswith("+js") or BAD_PSEUDO.search(sel) or sel.count('"') % 2 or sel.count("'") % 2:
            return False
        inc, exc = [], []
        if domains_s:
            for d in domains_s.split(","):
                d = d.strip().lower()
                if not d:
                    continue
                if "*" in d:
                    return False  # google.* и подобные не поддерживаем
                (exc if d.startswith("~") else inc).append(d.lstrip("~"))
            if not inc and not exc:
                return False
        if unhide:
            for d in inc:
                self.host_unhide.setdefault(d, set()).add(sel)
            return bool(inc)
        if not inc:
            if exc:
                return False  # общее правило с исключениями — пропускаем ради безопасности
            if SIMPLE_ID.match(sel):
                if len(self.gen_ids) < MAX_GENERIC_SIMPLE:
                    self.gen_ids.add(sel[1:])
            elif SIMPLE_CLASS.match(sel):
                if len(self.gen_classes) < MAX_GENERIC_SIMPLE:
                    self.gen_classes.add(sel[1:])
            elif len(self.gen_complex) < MAX_GENERIC_COMPLEX:
                self.gen_complex.append(sel)
            return True
        ex = tuple(exc)
        for d in inc:
            self.host_hide.setdefault(d, []).append((sel, ex))
        return True

    # ---------- решения ----------
    def match_network(self, url, host, first_host, rtype):
        """Возвращает True, если запрос нужно заблокировать правилами этого движка."""
        if self.site_allowed(host, first_host):
            return False
        url = url[:2048]
        toks = set(TOKEN_RE.findall(url))
        fp = first_host or ""
        is_third = bool(fp) and site_of(host) != site_of(fp)
        fp_chain = host_chain(fp) if fp else []
        if self.important.count and self.important.find(url, toks, rtype, is_third, fp_chain):
            return True
        if not self.block.count:
            return False
        if self.block.find(url, toks, rtype, is_third, fp_chain) is None:
            return False
        if self.allow.count and self.allow.find(url, toks, rtype, is_third, fp_chain):
            return False
        return True

    def site_allowed(self, host, first_host):
        """Для страницы этого сайта защита выключена правилом @@||сайт^$document."""
        if not self.allow_hosts:
            return False
        page = first_host or host
        return any(h in self.allow_hosts for h in host_chain(page)[:-1])

    def domain_blocked(self, host):
        for h in host_chain(host)[:-1]:
            if h in self.block_domains:
                return True
        return False

    def excepted(self, url, host, first_host, rtype):
        if not self.allow.count:
            return False
        url = url[:2048]
        fp = first_host or ""
        return self.allow.find(url, set(TOKEN_RE.findall(url)), rtype,
                               bool(fp) and site_of(host) != site_of(fp), host_chain(fp) if fp else []) is not None

    # ---------- косметика ----------
    def host_css(self, host):
        """CSS для конкретного сайта: правила только этого домена (по одному правилу на селектор)."""
        host = host.lower()
        cached = self._cos_cache.get(host)
        if cached is not None:
            self._cos_cache.move_to_end(host)
            return cached
        chain = host_chain(host)
        if any(h in self.elemhide_hosts for h in chain):
            result = ("", True)  # на этом сайте скрытие блоков отключено целиком
            self._cos_cache[host] = result
            return result
        unhide = set()
        for h in chain:
            unhide |= self.host_unhide.get(h, set())
        specific_off = any(h in self.specifichide_hosts for h in chain)
        sels, seen = [], set()
        for h in ([] if specific_off else chain):
            for sel, ex in self.host_hide.get(h, ()):
                if sel in seen or sel in unhide:
                    continue
                if ex and any(e in chain for e in ex):
                    continue
                seen.add(sel)
                sels.append(sel)
        generic_off = any(h in self.generichide_hosts for h in chain)
        if not generic_off and unhide:
            gcs = self.gen_complex_set()
            for s in unhide:
                if ((SIMPLE_ID.match(s) and s[1:] in self.gen_ids)
                        or (SIMPLE_CLASS.match(s) and s[1:] in self.gen_classes) or s in gcs):
                    generic_off = True  # сайт исключил общее правило — на нём общее скрытие выключаем целиком
                    break
        css = "".join(f"{s}{{display:none!important}}\n" for s in sels)
        result = (css, generic_off)
        self._cos_cache[host] = result
        if len(self._cos_cache) > 300:
            self._cos_cache.popitem(last=False)
        return result

    def gen_complex_set(self):
        s = getattr(self, "_gcs", None)
        if s is None or len(s) != len(set(self.gen_complex)):
            s = self._gcs = set(self.gen_complex)
        return s

    def generic_js(self):
        """Часть скрипта с общими правилами (строится один раз после загрузки списков)."""
        if self._generic_js is None:
            import json

            css = "".join(f"{s}{{display:none!important}}\n" for s in self.gen_complex)
            self._generic_js = (json.dumps(css), json.dumps(sorted(self.gen_ids)), json.dumps(sorted(self.gen_classes)))
        return self._generic_js
