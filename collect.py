"""Collects job posts, tags them, and writes site/data/jobs.json. Standard library only."""
import html, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
OUT = ROOT / "site" / "data" / "jobs.json"
NOW = datetime.now(timezone.utc)

# ---------- helpers ----------
def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "industrial-design-jobs/1.0", "Accept": "application/json"})
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception:
            if attempt:
                raise
            time.sleep(2)

def text(s):
    s = html.unescape(html.unescape(s or ""))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()

def iso(v):
    if not v:
        return None
    try:
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000, timezone.utc).isoformat()
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None

def has(p, s):
    return re.search(p, s, re.I) is not None

# ---------- sources: each returns raw posts ----------
def greenhouse(token, name):
    d = get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true")
    for j in d["jobs"]:
        places = [(j.get("location") or {}).get("name", "")] + [o.get("location") or o.get("name") or "" for o in j.get("offices") or []]
        yield dict(id=f"gh-{token}-{j['id']}", title=j["title"], company=name, location=places[0],
                   all_locations="; ".join(p for p in places if p), url=j["absolute_url"],
                   body=text(j.get("content")), posted=iso(j.get("first_published") or j.get("updated_at")))

def lever(token, name):
    for j in get(f"https://api.lever.co/v0/postings/{token}?mode=json"):
        c = j.get("categories") or {}
        body = " ".join([j.get("descriptionPlain") or "", j.get("additionalPlain") or ""] +
                        [text(x.get("content")) for x in j.get("lists") or []])
        r = j.get("salaryRange") or {}
        yield dict(id=f"lv-{j['id']}", title=j["text"], company=name, location=c.get("location") or "",
                   all_locations="; ".join(c.get("allLocations") or []), url=j["hostedUrl"], body=text(body),
                   posted=iso(j.get("createdAt")), mode=j.get("workplaceType"), country=j.get("country"),
                   pay=(r.get("min"), r.get("max")) if r.get("currency") == "USD" else None, pay_per=r.get("interval"))

def ashby(token, name):
    for j in get(f"https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true")["jobs"]:
        if j.get("isListed") is False:
            continue
        other = [x.get("location", "") for x in j.get("secondaryLocations") or []]
        yield dict(id=f"as-{j['id']}", title=j["title"], company=name, location=j.get("location") or "",
                   all_locations="; ".join(other), url=j["jobUrl"], body=text(j.get("descriptionPlain")),
                   posted=iso(j.get("publishedAt")), mode=j.get("workplaceType") or ("remote" if j.get("isRemote") else None))

def nyc(term):
    q = urllib.parse.urlencode({"$q": term, "$limit": 300, "$order": "posting_date DESC"})
    for j in get(f"https://data.cityofnewyork.us/resource/kpav-sd4t.json?{q}"):
        pay = None
        try:
            pay = (float(j["salary_range_from"]), float(j["salary_range_to"]))
        except (KeyError, ValueError):
            pass
        body = " ".join(j.get(k) or "" for k in ("job_description", "minimum_qual_requirements", "preferred_skills"))
        yield dict(id=f"nyc-{j['job_id']}", title=j["business_title"], company=(j.get("agency") or "City of New York").title(),
                   location="New York, NY", all_locations="", body=text(body), posted=iso(j.get("posting_date")),
                   url="https://cityjobs.nyc.gov/jobs?" + urllib.parse.urlencode({"q": j["job_id"]}),
                   pay=pay, pay_per=j.get("salary_frequency"), level_hint=j.get("career_level"))

def adzuna(search):
    p = dict(search, app_id=os.environ["ADZUNA_APP_ID"], app_key=os.environ["ADZUNA_APP_KEY"],
             results_per_page=50, sort_by="date", max_days_old=30)
    if "where" in p:
        p["distance"] = 40
    for j in get("https://api.adzuna.com/v1/api/jobs/us/search/1?" + urllib.parse.urlencode(p))["results"]:
        real = str(j.get("salary_is_predicted")) != "1" and j.get("salary_min")
        loc = j.get("location") or {}
        yield dict(id=f"az-{j['id']}", title=text(j["title"]), company=(j.get("company") or {}).get("display_name") or "Company not listed",
                   location=loc.get("display_name") or "", all_locations="; ".join(loc.get("area") or []), url=j["redirect_url"],
                   body=text(j.get("description")), posted=iso(j.get("created")),
                   pay=(j["salary_min"], j.get("salary_max")) if real else None, partial=True)

# ---------- tagging ----------
PHYSICAL = r"industrial design|physical product|consumer product|hard ?goods|soft goods|furniture|lighting|solidworks|rhino|keyshot|injection mold|prototyp\w+ (?:in|with) (?:foam|clay)|manufactur|cmf\b|3d print|medical device"
CORE = r"industrial design|\bcmf\b|colou?r,? materials?,? (?:and|&) finish|(?:furniture|lighting|footwear|toy|packaging|soft goods|hard ?goods|accessories|handbag|housewares|homewares|tabletop|exhibit(?:ion)?|model|transportation) design|\bmodel ?maker"
ADJACENT = r"design (?:research|strateg)|(?:ux|user|user experience|human[- ]centered) research|human factors|usability|ergonomic|service design|experience strateg|innovation (?:strateg|design|consult)|urban design|public (?:space|realm) design|accessib\w+ design|inclusive design|street(?:scape)? design|wayfinding"
WAY_IN = r"product develop(?:ment|er)|design (?:operations|ops|program|project|producer|coordinat|assistant|apprentice|fellow|associate|intern|co-?op)|(?:hardware|physical|consumer) product manag|prototyp|fabricat|materials? (?:research|library|specialist)|apprentic\w+.*design|design engineer|studio (?:assistant|coordinator|manager)|transportation planner|mobility"
NOT_ID = r"software|firmware|\bui\b|web design|interior design|graphic design|electrical|structural|civil eng|\bhvac|plumbing|machine learning|\bdata (?:scien|engin|analy)|sales|account exec|nurse|floral|fashion stylist"
PRODUCT_DESIGNER = r"product design"

def track(title, body):
    if has(CORE, title):
        return "Core industrial design"
    if has(ADJACENT, title):
        return "Adjacent"
    if has(NOT_ID, title):
        return None
    if has(PRODUCT_DESIGNER, title):
        return "Core industrial design" if has(PHYSICAL, body) and has(r"industrial design|solidworks|rhino|keyshot|manufactur", body) else None
    if has(WAY_IN, title) and has(PHYSICAL + "|design", body):
        return "Way in"
    if has(r"\bdesign", title) and has(r"industrial design", body):
        return "Way in"
    return None

NYC = r"new york|\bnyc\b|manhattan|brooklyn|queens\b|bronx|staten island|jersey city|hoboken|long island city|newark, n|secaucus|yonkers|white plains|stamford|\bNY\b"
NOT_NYC = r"\b(?:albany|buffalo|rochester|syracuse|ithaca|binghamton|utica|corning)\b"
STATES = r",\s*(?:A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b"
ABROAD = r"canada|toronto|united kingdom|\buk\b|london|europe|emea|germany|france|india|china|japan|australia|(?<!new )mexico|brazil|latam|apac|singapore|ireland|netherlands|poland|spain|portugal|philippines|argentina|colombia"

def place(j):
    """NYC area in any work mode; anywhere else in the US only when remote. Returns (area, mode) or None."""
    loc = f"{j['location']}; {j.get('all_locations') or ''}"
    head = f"{j['title']} {loc}"
    given = (j.get("mode") or "").lower().replace("-", "").replace("_", "")
    b = j["body"]
    if given in ("remote", "hybrid", "onsite"):
        mode = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "In person"}[given]
    elif has(r"hybrid", head):
        mode = "Hybrid"
    elif has(r"\bremote\b", head) and not has(r"not remote|non-remote", head):
        mode = "Remote"
    elif has(r"(?:fully|100%|completely) remote|remote[- ](?:first|position|role|job|within|in the u)|(?:role|position|job) is remote", b) and not has(r"not (?:a |eligible for )?(?:fully )?remote", b):
        mode = "Remote"
    elif has(r"\bhybrid (?:role|position|work|schedule|model|environment)|\d days? (?:a|per) week in|\d days? in[- ](?:the )?office", b):
        mode = "Hybrid"
    elif has(r"on-?site|in[- ]person|in[- ]office", head + " " + b):
        mode = "In person"
    else:
        mode = "Work mode not stated"
    near = has(NYC, loc) and not has(NOT_NYC, j["location"])
    if near:
        return "NYC area", mode
    if mode == "Remote":
        us = has(r"united states|\bU\.?S\.?A?\b|nationwide", loc) or re.search(STATES, loc) is not None or j.get("country") == "US" or j["id"].startswith("az-")
        if us or not has(ABROAD, loc):
            return "US remote", mode
    return None

def level(title, body, hint=""):
    for name, p in [("Internship", r"\bintern(?:ship)?s?\b|\bco-?op\b"), ("Apprenticeship", r"apprentic|fellow(?:ship)?\b"),
                    ("Director", r"director|head of|\bvp\b|vice president|chief"),
                    ("Lead", r"\blead\b|principal|\bstaff\b|manager"), ("Senior", r"\bsenior\b|\bsr\b|\biii\b"),
                    ("Junior", r"junior|\bjr\b|entry|assistant|associate|graduate|trainee|coordinator")]:
        if has(p, title):
            return name, False
    if has(r"student", hint or ""):
        return "Internship", False
    if has(r"entry", hint or ""):
        return "Junior", False
    m = re.search(r"(\d{1,2})\s*(?:\+|(?:-|–|to)\s*\d{1,2}\+?)?\s*(?:or more )?years?(?:'|’)?[^.]{0,40}(?:experience|design|professional)", body, re.I)
    if m:
        n = int(m.group(1))
        return ("Junior" if n <= 2 else "Mid" if n <= 4 else "Senior" if n < 10 else "Lead"), True
    return "Level not stated", False

INDUSTRY = [("Health and medical", r"medical device|healthcare|health care|\bpatients?\b|clinical|surgical|oral care"),
            ("Mobility", r"\btransit\b|mobility|automotive|vehicle|micromobility|\bbikes?\b|transportation"),
            ("Public space", r"public (?:space|realm)|streetscape|street furniture|urban design|parks? department|civic|wayfinding"),
            ("Furniture and lighting", r"furniture|lighting"),
            ("Home and appliances", r"appliance|housewares|homewares|kitchen|home goods|prefab|modular hous|\bhousing\b"),
            ("Consumer electronics", r"consumer electronics|wearable|smart home|electronics"),
            ("Packaging", r"packaging"), ("Soft goods and footwear", r"soft goods|footwear|handbag|apparel|luggage"),
            ("Toys", r"\btoys?\b"), ("Design consultancy", r"design (?:consultancy|firm|studio)|consultancy")]
BACKGROUND = [("Public health", r"public health|healthcare|health care|medical device|patient|health equity|clinical"),
              ("User research", r"user research|design research|ux research|usability|ethnograph|qualitative|human factors|interviews with users"),
              ("City planning", r"public (?:space|realm)|urban|\btransit\b|mobility|streetscape|\bcity\b[^.]{0,40}plan|planning department|community engagement"),
              ("Product management", r"roadmap|product manage|product strategy|go-to-market|cross-functional"),
              ("Economics", r"econom(?:ic|ics)\b|market (?:research|analysis)|pricing|business case"),
              ("Coaching", r"\bcoach(?:ing)?\b|\bmentor|facilitat")]

def requirements(b):
    t = []
    if has(r"portfolio", b):
        t.append("Portfolio required" if not has(r"portfolio[^.]{0,40}(?:optional|preferred|a plus)", b) else "Portfolio optional")
    m = re.search(r"(?:degree|bachelor|bfa|bs|master)[^.]{0,80}industrial design[^.]{0,120}", b, re.I)
    if m:
        t.append("ID or related accepted" if has(r"related|equivalent|similar|or other|,\s*or\b", m.group(0)) else "ID degree listed")
    if has(r"solidworks|rhino|keyshot|creo\b|fusion 360|\bcad\b", b):
        t.append("CAD skills")
    if has(r"enrolled|current(?:ly)? (?:a )?student|pursuing a|working toward", b):
        t.append("May need enrollment")
    if has(r"career chang|non-?traditional background|transferable|equivalent (?:practical |work |professional )?experience|all backgrounds|diverse backgrounds|adjacent field", b):
        t.append("Open to career changers")
    return t

def pay_label(j):
    lo = hi = None
    if j.get("pay") and j["pay"][0]:
        lo, hi = j["pay"][0], j["pay"][1] or j["pay"][0]
    else:
        m = re.search(r"\$\s?(\d{2,3}(?:,\d{3})?(?:\.\d+)?)\s*(k)?\s*(?:/\s?\w+|USD)?\s*(?:-|–|—|to|and)\s*\$?\s?(\d{2,3}(?:,\d{3})?(?:\.\d+)?)\s*(k)?", j["body"], re.I)
        if m:
            lo, hi = (float(m.group(i).replace(",", "")) for i in (1, 3))
            if m.group(4) or m.group(2):
                lo, hi = lo * 1000 if lo < 1000 else lo, hi * 1000 if hi < 1000 else hi
    if not lo:
        return None
    if lo > hi:
        return None
    f = lambda n: f"${n:,.0f}" if n >= 1000 or n == int(n) else f"${n:,.2f}"
    rng = f(lo) if lo == hi else f"{f(lo)} to {f(hi)}"
    if lo >= 15000:
        return rng + " a year"
    if lo < 200 and (j.get("pay") or has(r"hour|/\s?hr", j["body"])) and not has(r"day", j.get("pay_per") or ""):
        return rng + " an hour"
    return None

def tag(j):
    t = track(j["title"], j["body"])
    p = place(j)
    if not t or not p:
        return None
    b = f"{j['title']}. {j['body']}"
    lv, inferred = level(j["title"], j["body"], j.get("level_hint"))
    bg = [n for n, r in BACKGROUND if has(r, b)]
    req = requirements(b)
    ind = [n for n, r in INDUSTRY if has(r, b)][:2]
    # Order only. Nothing is removed because of this number.
    score = {"Core industrial design": 40, "Adjacent": 30, "Way in": 24}[t] + min(len(bg), 3) * 8
    score += 12 * ("Open to career changers" in req) + 5 * ("ID or related accepted" in req) - 6 * ("ID degree listed" in req)
    score += 4 * (p[0] == "NYC area") + (4 if lv in ("Internship", "Apprenticeship", "Junior") else 0)
    return dict(id=j["id"], title=j["title"].strip(), company=j["company"], location=j["location"] or p[0], url=j["url"],
                posted=j.get("posted"), track=t, level=lv, level_inferred=inferred, area=p[0], mode=p[1], industry=ind,
                background=bg, requirements=req, pay=pay_label(j), partial=bool(j.get("partial")), score=score)

# ---------- run ----------
def key(j):
    n = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    return n(j["company"])[:14] + "|" + n(j["title"]) + "|" + j["area"]

def main():
    cfg = json.loads((ROOT / "sources.json").read_text())
    old = json.loads(OUT.read_text()) if OUT.exists() else {"jobs": []}
    tasks = [(f"greenhouse:{t}", greenhouse, (t, n)) for t, n in cfg["greenhouse"].items()]
    tasks += [(f"lever:{t}", lever, (t, n)) for t, n in cfg["lever"].items()]
    tasks += [(f"ashby:{t}", ashby, (t, n)) for t, n in cfg["ashby"].items()]
    tasks += [(f"nyc:{t}", nyc, (t,)) for t in cfg["nyc_city_jobs"]]
    az = cfg["adzuna"]
    has_key = bool(os.environ.get("ADZUNA_APP_ID") and os.environ.get("ADZUNA_APP_KEY"))
    cursor = old.get("adzuna_cursor", 0)
    if has_key:
        n = len(az["searches"])
        for i in range(min(az["calls_per_run"], n)):
            k = (cursor + i) % n
            tasks.append((f"adzuna:{k}", adzuna, (az["searches"][k],)))
        cursor = (cursor + az["calls_per_run"]) % n

    fresh, ok, failed = {}, set(), []
    for name, fn, args in tasks:
        try:
            n = 0
            for raw in fn(*args):
                n += 1
                j = tag(raw)
                if j:
                    j["source"] = name
                    fresh.setdefault(j["id"], j)
            ok.add(name)
            print(f"ok    {name}: {n} posts read")
        except Exception as e:
            # Never print the URL: it can hold the API key.
            failed.append(name)
            print(f"FAIL  {name}: {type(e).__name__} {getattr(e, 'code', '')}")
    if not ok:
        sys.exit("Every source failed. Keeping the previous job list.")

    before = {j["id"]: j for j in old["jobs"]}
    for j in fresh.values():
        j["first_seen"] = before.get(j["id"], {}).get("first_seen", NOW.isoformat())
        j["last_seen"] = NOW.isoformat()
    # Adzuna searches rotate, so a missing post is not proof it closed: keep 3 days. Same if a board is down.
    configured = {t[0] for t in tasks} | {f"adzuna:{i}" for i in range(len(az["searches"]))}
    for i, j in before.items():
        if i in fresh or j["source"] not in configured:
            continue
        waits = j["source"].startswith("adzuna:") or j["source"] not in ok
        if waits and NOW - datetime.fromisoformat(j["last_seen"]) < timedelta(days=3):
            fresh[i] = j

    unique = {}
    for j in sorted(fresh.values(), key=lambda j: j["partial"]):  # employer posts win over aggregator copies
        unique.setdefault(key(j), j)
    jobs = sorted(unique.values(), key=lambda j: (-j["score"], j["title"]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"updated": NOW.isoformat(), "sources_ok": len(ok), "sources_failed": failed,
                               "adzuna_on": has_key, "adzuna_cursor": cursor, "jobs": jobs}, indent=1, ensure_ascii=False))
    print(f"{len(jobs)} jobs written; {len(failed)} sources failed")

if __name__ == "__main__":
    main()
