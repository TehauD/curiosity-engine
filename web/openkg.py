"""The open knowledge graph and its read-only API.

Everything here is static: files under /api/v1/ rebuilt after each engine run, readable from any site (CORS), with no
key and nothing to run. The graph keeps the engine's notes apart from the works they describe, and every edge says
what asserted it (the reading model, an embedding, bibliographic metadata, or how the engine searched), so a reader can
weigh a "this extends that" from a model differently from a citation count from OpenAlex.

Versioning: within v1, fields and files are only ever added. A change that would break a reader gets /api/v2/."""
import csv
import io
import json
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html import escape as E

VERSION = "v1"
INTERNAL = {"arm", "pull", "taste_p", "slug", "vec"}   # engine bookkeeping, not knowledge

# What each kind of node is, and what each predicate asserts and on what basis.
KINDS = [
    ("discovery", "Note", "The engine's note on one source: summary, appraisal, claims, concepts. Machine-written."),
    ("work", "ScholarlyArticle", "The source itself (paper, article or page) with its identifiers: DOI, arXiv id, OpenAlex id, URL."),
    ("topic", "DefinedTerm", "A territory the engine searches, set by hand in its configuration."),
    ("concept", "DefinedTerm", "A concept named in one or more notes, normalised to lower case."),
    ("question", "Question", "An open or settled question the engine asked and searches for."),
    ("theme", "DefinedTerm", "A cluster of discoveries found by embedding similarity, recomputed each run."),
    ("person", "Person", "A researcher who wrote a work: name, ORCID and OpenAlex id, as in the scholarly record."),
    ("institution", "Organization", "An institution named in an author's affiliation on a paper, with its ROR id when it has one."),
]
PREDICATES = [
    ("describes", "discovery", "work", "engine", "The note is about this work."),
    ("in_topic", "discovery", "topic", "search", "The engine found it while searching this topic."),
    ("mentions", "discovery", "concept", "model", "The reading model named this concept in the note."),
    ("in_theme", "discovery", "theme", "embedding", "Embedding clustering put the discovery in this theme."),
    ("related", "discovery", "discovery", "model", "A named relationship, read as subject–relation–object (this extends that, contradicts that …), written by the linking model, with the embedding similarity that prompted it."),
    ("evidence_for", "discovery", "question", "model", "Judged evidence for an engine question; for challenge questions, by two models from different families."),
    ("close_to", "discovery", "discovery", "embedding", "Close in meaning across two topics, but no relationship has been written yet. A lead, not a claim."),
    ("tied_to", "topic", "topic", "derived", "Counts of written links and shared concepts between two topics."),
    ("authored", "person", "work", "metadata", "The person is an author of the work (from its authorships in OpenAlex, or the source's own author list)."),
    ("affiliated_with", "person", "institution", "metadata", "The person gave this affiliation on at least one paper here."),
    ("coauthor_of", "person", "person", "derived", "The two wrote at least one of these works together; `works` counts how many."),
]
BASIS = {"engine": "how the site is built", "search": "the engine's own search configuration", "model": "a language model's judgement (check it)",
         "embedding": "vector similarity, no reading involved", "metadata": "bibliographic sources (arXiv, OpenAlex, Crossref)", "derived": "counted from the edges above"}


class SafeCSV:
    """csv.writer that defuses spreadsheet formulas (a cell starting with = + - @ gets a leading apostrophe)."""
    def __init__(self, f):
        self.w = csv.writer(f)

    def writerow(self, row):
        self.w.writerow(["'" + c if isinstance(c, str) and c[:1] in ("=", "+", "-", "@", "\t", "\r") else c for c in row])


def cslug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "x"


class OpenKG:
    def __init__(self, site):
        self.S = site
        self.base = (site.site.get("url") or "https://discover.the-daily.studio").rstrip("/")
        self.api = f"{self.base}/api/{VERSION}"
        self.generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.files = []   # (path, description) for the catalogue and docs

    # ── identifiers ──
    def iri(self, kind, key):
        return {"discovery": f"{self.api}/discoveries/{key}.json", "topic": f"{self.api}/topics/{key}.json",
                "concept": f"{self.api}/concepts/{key}.json", "question": f"{self.api}/questions.json#{key}",
                "theme": f"{self.base}/clusters/{key}/", "work": f"{self.api}/works.json#{key}",
                "person": f"{self.api}/people/{key}.json", "institution": f"{self.api}/institutions.json#{key}"}[kind]

    @staticmethod
    def work_key(it):
        b, a = it.get("biblio") or {}, it.get("authority") or {}
        if b.get("doi") or a.get("published_doi"):
            return "doi:" + (b.get("doi") or a["published_doi"]).lower().replace("https://doi.org/", "")
        if b.get("arxiv_id"):
            return "arxiv:" + re.sub(r"v\d+$", "", b["arxiv_id"])
        return "url:" + it["id"]

    def work(self, it):
        b, a = it.get("biblio") or {}, it.get("authority") or {}
        k = self.work_key(it)
        same = [u for u in ((f"https://doi.org/{k[4:]}" if k.startswith("doi:") else None),
                            (f"https://arxiv.org/abs/{k[6:]}" if k.startswith("arxiv:") else None),
                            (f"https://arxiv.org/abs/{re.sub(r'v[0-9]+$', '', b['arxiv_id'])}" if b.get("arxiv_id") and not k.startswith("arxiv:") else None),
                            a.get("openalex")) if u]
        return {"key": k, "title": it.get("original_title") or it["title"], "authors": b.get("authors") or [], "url": it.get("url"),
                "same_as": same, "published": it.get("published") or None, "source": it.get("source"),
                "status": a.get("status"), "venue": a.get("venue"), "cited_by": a.get("cited_by"), "retracted": a.get("retracted"),
                "open_access": a.get("oa_url"), "checked": a.get("checked")}

    # ── the graph ──
    def graph(self):
        S, its = self.S, self.S.by_date
        nodes, edges = {}, []
        node = lambda kind, key, label, **kw: nodes.setdefault(f"{kind}:{key}", {"id": f"{kind}:{key}", "kind": kind, "label": label, "iri": self.iri(kind, key), **kw})
        edge = lambda s, p, o, basis, **kw: edges.append({"s": s, "p": p, "o": o, "basis": basis, **{k: v for k, v in kw.items() if v not in (None, "")}})
        for t in S.topics:
            node("topic", t["id"], t["name"], url=f"{self.base}/topics/{t['id']}/")
        cl = {c["id"]: c for c in S.clusters}
        for c in S.clusters:
            node("theme", c["id"], c.get("label") or c["id"], url=f"{self.base}/clusters/{c['id']}/")
        qs = {q["id"]: q for q in S.questions}
        for q in S.questions:
            node("question", q["id"], q.get("text", ""), status=q.get("status"), url=f"{self.base}/questions/#{q['id']}")
        for it in its:
            d = f"discovery:{it['id']}"
            node("discovery", it["id"], it["title"], url=self.base + S.url(it), date=it.get("date"), topic=it["topic"])
            w = self.work(it)
            node("work", w["key"], w["title"], url=w["url"], same_as=w["same_as"])
            edge(d, "describes", f"work:{w['key']}", "engine")
            edge(d, "in_topic", f"topic:{it['topic']}", "search")
            for c in it.get("concepts") or []:
                node("concept", cslug(c), c, url=f"{self.base}/concepts/{cslug(c)}/")
                edge(d, "mentions", f"concept:{cslug(c)}", "model")
            th = S.item_cluster.get(it["id"])
            if th in cl:
                edge(d, "in_theme", f"theme:{th}", "embedding")
            for l in it.get("links") or []:
                if not l.get("back") and l["id"] in S.items:
                    edge(d, "related", f"discovery:{l['id']}", "model", relation=l.get("relation"), similarity=l.get("score"), note=l.get("note"))
            ev = set(it.get("answers") or [])
            for qid in ev:
                if qid in qs:
                    edge(d, "evidence_for", f"question:{qid}", "model")
        seen = {(e["s"], e["o"]) for e in edges if e["p"] == "evidence_for"}
        for q in S.questions:   # evidence recorded on the question but not on the discovery
            for iid in q.get("evidence") or []:
                if iid in S.items and (f"discovery:{iid}", f"question:{q['id']}") not in seen:
                    edge(f"discovery:{iid}", "evidence_for", f"question:{q['id']}", "model")
        PP = getattr(S, "people", None)
        if PP:
            for k, p in PP.P.items():
                node("person", k, p["name"], url=self.base + p["url"], orcid=p.get("orcid"), openalex=p.get("openalex"))
                for iid in p["items"]:
                    edge(f"person:{k}", "authored", f"work:{self.work_key(S.items[iid])}", "metadata")
                for ik, a in p["aff"].items():
                    i = PP.inst[ik]
                    node("institution", ik, i["name"], ror=i.get("ror"), country=i.get("country"))
                    edge(f"person:{k}", "affiliated_with", f"institution:{ik}", "metadata")
            pairs = Counter()
            for keys in PP.by_item.values():
                ks = sorted(set(keys))
                if len(ks) <= 40:   # huge collaborations would add thousands of edges that say little
                    for i, a in enumerate(ks):
                        for b in ks[i + 1:]:
                            pairs[(a, b)] += 1
            for (a, b), n in sorted(pairs.items()):
                edge(f"person:{a}", "coauthor_of", f"person:{b}", "derived", works=n)
        linked = {frozenset((e["s"], e["o"])) for e in edges if e["p"] == "related"}
        for pair, rows in ((S.A.get("across") or {}).get("pairs") or {}).items():
            for a, b, s, lk in rows:
                if a in S.items and b in S.items and not lk and frozenset((f"discovery:{a}", f"discovery:{b}")) not in linked:
                    edge(f"discovery:{a}", "close_to", f"discovery:{b}", "embedding", similarity=round(s, 3))
        tie = defaultdict(lambda: [0, 0])
        for e in edges:
            if e["p"] == "related":
                ta, tb = nodes[e["s"]]["topic"], nodes[e["o"]]["topic"]
                if ta != tb:
                    tie[tuple(sorted((ta, tb)))][0] += 1
        per = defaultdict(set)
        for it in its:
            for c in it.get("concepts") or []:
                per[c].add(it["topic"])
        for c, ts in per.items():
            ts = sorted(ts)
            for i, a in enumerate(ts):
                for b in ts[i + 1:]:
                    tie[(a, b)][1] += 1
        for (a, b), (nl, nc) in sorted(tie.items()):
            edge(f"topic:{a}", "tied_to", f"topic:{b}", "derived", links=nl, shared_concepts=nc)
        return list(nodes.values()), edges

    # ── JSON-LD (schema.org plus a small vocabulary documented at /api/) ──
    def context(self):
        return {"@vocab": "https://schema.org/", "ce": f"{self.base}/api/#", "id": "@id", "type": "@type",
                "ce:relation": {"@type": "@vocab"}, "ce:similarity": {"@type": "http://www.w3.org/2001/XMLSchema#double"}}

    def ld_discovery(self, it, with_work=True):
        S, w = self.S, self.work(it)
        ld = {"@id": self.iri("discovery", it["id"]), "@type": ["CreativeWork", "ce:Note"], "name": it["title"], "url": self.base + S.url(it),
              "abstract": it.get("summary", ""), "dateCreated": it.get("added") or it.get("date"), "inLanguage": "en",
              "license": "https://creativecommons.org/licenses/by/4.0/", "isAccessibleForFree": True,
              "creator": {"@type": "SoftwareApplication", "name": "Discover curiosity engine", "url": self.base + "/methods/"},
              "about": {"@id": self.iri("work", w["key"])} if not with_work else {
                  "@id": self.iri("work", w["key"]), "@type": "ScholarlyArticle", "name": w["title"], "url": w["url"], "sameAs": w["same_as"],
                  **({"datePublished": w["published"]} if w["published"] else {}),
                  "author": self.ld_authors(it, w)},
              "isPartOf": {"@id": self.iri("topic", it["topic"]), "@type": "DefinedTerm", "name": S.tmap.get(it["topic"], {}).get("name", it["topic"])},
              "keywords": [{"@id": self.iri("concept", cslug(c)), "@type": "DefinedTerm", "name": c} for c in it.get("concepts") or []]}
        ev = it.get("evidence") or {}
        if ev.get("type"):
            ld["ce:evidenceClass"] = ev["type"]
        rel = [{"@type": "ce:Link", "ce:target": {"@id": self.iri("discovery", l["id"])}, "ce:relation": "ce:" + cslug(l.get("relation") or "related"),
                **({"ce:similarity": l["score"]} if l.get("score") is not None else {})}
               for l in it.get("links") or [] if not l.get("back") and l["id"] in S.items]
        if rel:
            ld["ce:related"] = rel
        return ld

    def ld_authors(self, it, w):
        PP = getattr(self.S, "people", None)
        keys = (PP.by_item.get(it["id"]) if PP else None) or []
        if not keys:
            return [{"@type": "Person", "name": a} for a in w["authors"][:20]]
        out = []
        for k in keys[:20]:
            p = PP.P[k]
            same = [x for x in (p.get("orcid"), f"https://openalex.org/{p['openalex']}" if p.get("openalex") else None) if x]
            out.append({"@id": self.iri("person", k), "@type": "Person", "name": p["name"], "url": self.base + p["url"], **({"sameAs": same} if same else {})})
        return out

    def jsonld(self, nodes):
        S = self.S
        g = [self.ld_discovery(it) for it in S.by_date]
        g += [{"@id": n["iri"], "@type": "DefinedTerm", "name": n["label"], "url": n["url"],
               "inDefinedTermSet": f"{self.api}/{'topics' if n['kind'] == 'topic' else 'concepts' if n['kind'] == 'concept' else 'themes'}.json"}
              for n in nodes if n["kind"] in ("topic", "concept", "theme")]
        PP = getattr(S, "people", None)
        if PP:
            for k, p in PP.P.items():
                same = [x for x in (p.get("orcid"), f"https://openalex.org/{p['openalex']}" if p.get("openalex") else None) if x]
                g.append({"@id": self.iri("person", k), "@type": "Person", "name": p["name"], "url": self.base + p["url"], **({"sameAs": same} if same else {}),
                          "affiliation": [{"@id": self.iri("institution", ik)} for ik in p["aff"]]})
            for ik, i in PP.inst.items():
                g.append({"@id": self.iri("institution", ik), "@type": "Organization", "name": i["name"], **({"sameAs": [i["ror"]]} if i.get("ror") else {}),
                          **({"address": {"@type": "PostalAddress", "addressCountry": i["country"]}} if i.get("country") else {})})
        g += [{"@id": n["iri"], "@type": "Question", "text": n["label"], "url": n["url"], "ce:status": n.get("status")} for n in nodes if n["kind"] == "question"]
        for q in S.questions:
            for iid in q.get("evidence") or []:
                if iid in S.items:
                    g.append({"@id": self.iri("discovery", iid), "ce:evidenceFor": {"@id": self.iri("question", q["id"])}})
        g.insert(0, {"@id": f"{self.api}/graph.jsonld", "@type": "Dataset", "name": "Discover open knowledge graph", "dateModified": self.generated,
                     "license": "https://creativecommons.org/licenses/by/4.0/", "url": f"{self.base}/api/"})
        return {"@context": self.context(), "@graph": g}

    # ── writing ──
    def put(self, rel, obj, desc=None, raw=False, pack=False):
        self.S.write(f"api/{VERSION}/{rel}", obj if raw else json.dumps(obj, ensure_ascii=False, separators=(",", ":")), pack=pack)
        if desc:
            self.files.append((rel, desc))

    def envelope(self, kind, data, **kw):
        return {"api": VERSION, "kind": kind, "generated": self.generated, "license": "CC-BY-4.0 (engine notes); sources keep their own terms",
                "docs": f"{self.base}/api/", **kw, "data": data}

    def build(self):
        S = self.S
        nodes, edges = self.graph()
        self.nodes, self.edges = nodes, edges
        byid = {n["id"]: n for n in nodes}
        out_e, in_e = defaultdict(list), defaultdict(list)
        for e in edges:
            out_e[e["s"]].append(e)
            in_e[e["o"]].append(e)
        lab = lambda nid: byid.get(nid, {}).get("label")

        # discoveries
        listing = []
        for it in S.by_date:
            a = it.get("authority") or {}
            listing.append({"id": it["id"], "title": it["title"], "topic": it["topic"], "date": it.get("date"), "kind": it.get("kind"),
                            "evidence": (it.get("evidence") or {}).get("type"), "status": a.get("status"), "concepts": it.get("concepts") or [],
                            "work": self.work_key(it), "url": self.base + S.url(it), "api": self.iri("discovery", it["id"])})
            rec = {k: v for k, v in it.items() if k not in INTERNAL}
            nid = f"discovery:{it['id']}"
            rec.update({"iri": self.iri("discovery", it["id"]), "html": self.base + S.url(it), "work": self.work(it),
                        "edges": {"out": [{**e, "label": lab(e["o"])} for e in out_e[nid]], "in": [{**e, "label": lab(e["s"])} for e in in_e[nid]]}})
            self.put(f"discoveries/{it['id']}.json", self.envelope("discovery", rec, jsonld=self.ld_discovery(it)), pack=True)
        self.put("discoveries.json", self.envelope("discoveries", listing, count=len(listing)),
                 "Every discovery: id, title, topic, date, evidence class, publication status, concepts, work key, links.")
        self.files.append(("discoveries/{id}.json", "One discovery in full: the note, its work, provenance, the claim check and every edge in and out, plus JSON-LD."))

        # works
        works = {}
        for it in S.by_date:
            w = self.work(it)
            works.setdefault(w["key"], {**w, "notes": []})["notes"].append(it["id"])
        self.put("works.json", self.envelope("works", list(works.values()), count=len(works)),
                 "The sources themselves, keyed by DOI, arXiv id or URL, with the notes written about each.")

        # topics
        tl = []
        for t in S.topics:
            m = S.maturity(t["id"])
            ties = [{"topic": (e["o"] if e["s"] == f"topic:{t['id']}" else e["s"]).split(":", 1)[1], "links": e.get("links", 0), "shared_concepts": e.get("shared_concepts", 0)}
                    for e in edges if e["p"] == "tied_to" and f"topic:{t['id']}" in (e["s"], e["o"])]
            members = [it["id"] for it in S.by_date if it["topic"] == t["id"]]
            conc = Counter(c for it in S.by_date if it["topic"] == t["id"] for c in it.get("concepts") or [])
            rec = {"id": t["id"], "name": t["name"], "description": t.get("description", ""), "iri": self.iri("topic", t["id"]), "html": f"{self.base}/topics/{t['id']}/",
                   "maturity": {k: m[k] for k in ("key", "label", "meaning", "n", "cross", "questions", "first")},
                   "discoveries": members, "top_concepts": conc.most_common(20), "ties": sorted(ties, key=lambda x: -(x["links"] * 3 + x["shared_concepts"]))}
            self.put(f"topics/{t['id']}.json", self.envelope("topic", rec))
            tl.append({k: rec[k] for k in ("id", "name", "description", "iri", "html")} | {"maturity": m["key"], "discoveries": len(members)})
        for old, new in (getattr(S, "merged", None) or {}).items():
            # A territory folded into another keeps its record, pointing at where its discoveries went.
            self.put(f"topics/{old}.json", self.envelope("topic", {"id": old, "merged_into": new, "html": f"{self.base}/topics/{new}/",
                                                                    "record": f"{self.api}/topics/{new}.json"}))
        self.put("topics.json", self.envelope("topics", tl, count=len(tl)), "The territories, with maturity and size.")
        if hasattr(S, "integrity_stats"):
            self.put("integrity.json", self.envelope("integrity", S.integrity_stats()),
                     "How much is checked: key claims by trace state, evidence and answers by label, links and who confirmed them, predictions graded, value weightings compared.")
        self.files.append(("topics/{id}.json", "One territory: maturity, members, most-named concepts and its ties to every other territory."))

        # concepts (two spellings can share a slug: merge them)
        cs = defaultdict(lambda: {"names": set(), "items": []})
        for c, its in S.concepts.items():
            cs[cslug(c)]["names"].add(c)
            cs[cslug(c)]["items"] += its
        co = defaultdict(Counter)
        for it in S.by_date:
            ks = {cslug(c) for c in it.get("concepts") or []}
            for a in ks:
                for b in ks - {a}:
                    co[a][b] += 1
        cl = []
        for k, v in sorted(cs.items()):
            its = list({it["id"]: it for it in v["items"]}.values())
            rec = {"id": k, "name": sorted(v["names"])[0], "aliases": sorted(v["names"])[1:], "iri": self.iri("concept", k), "html": f"{self.base}/concepts/{k}/",
                   "first_seen": min(it["date"] for it in its), "topics": sorted({it["topic"] for it in its}),
                   "discoveries": [it["id"] for it in its], "alongside": co[k].most_common(16)}
            self.put(f"concepts/{k}.json", self.envelope("concept", rec), pack=True)
            cl.append({"id": k, "name": rec["name"], "discoveries": len(its), "topics": len(rec["topics"]), "first_seen": rec["first_seen"]})
        cl.sort(key=lambda c: (-c["discoveries"], c["id"]))
        self.put("concepts.json", self.envelope("concepts", cl, count=len(cl)), "Every concept, how often and in how many territories it appears.")
        self.files.append(("concepts/{id}.json", "One concept: its discoveries, territories and the concepts it appears alongside."))

        # people and institutions
        PP = getattr(S, "people", None)
        if PP:
            pl = []
            for k, p in PP.P.items():
                pr = p["profile"]
                rec = {"id": k, "name": p["name"], "iri": self.iri("person", k), "html": self.base + p["url"], "orcid": p.get("orcid"),
                       "openalex": f"https://openalex.org/{p['openalex']}" if p.get("openalex") else None,
                       "discoveries": p["items"], "works": [self.work_key(S.items[i]) for i in p["items"]], "topics": dict(p["topics"]),
                       "affiliations": [{"id": ik, **{x: a.get(x) for x in ("name", "ror", "country")}, "as_of": a.get("date")} for ik, a in p["aff"].items()],
                       "coauthors": [[o, n] for o, n in p["co"].most_common(50)], "first_seen": p["first"], "last_seen": p["last"],
                       "record": {x: pr.get(x) for x in ("works", "cited_by", "institutions", "topics", "checked")} if pr else None}
                self.put(f"people/{k}.json", self.envelope("person", rec), pack=True)
                pl.append({"id": k, "name": p["name"], "orcid": p.get("orcid"), "discoveries": len(p["items"]), "topics": list(p["topics"]),
                           "affiliation": next(iter(p["aff"].values()), {}).get("name"), "html": rec["html"], "api": rec["iri"]})
            pl.sort(key=lambda x: (-x["discoveries"], x["name"]))
            self.put("people.json", self.envelope("people", pl, count=len(pl)), "The researchers who wrote the works: ORCID, affiliation, discoveries here, territories.")
            self.files.append(("people/{id}.json", "One researcher: identifiers, discoveries and works here, affiliations as printed, co-authors, and their public OpenAlex record."))
            il = [{"id": ik, "name": i["name"], "ror": i.get("ror"), "country": i.get("country"), "people": sorted(i["people"]), "discoveries": sorted(i["items"])}
                  for ik, i in sorted(PP.inst.items(), key=lambda kv: (-len(kv[1]["people"]), kv[1]["name"]))]
            self.put("institutions.json", self.envelope("institutions", il, count=len(il)), "Institutions in the authors' affiliations, with ROR ids, people and discoveries.")

        # questions, themes
        ql = [{k: v for k, v in q.items() if k not in ("vec", "candidates", "rejected", "queries", "searches", "last_searched", "embed_model")} | {"iri": self.iri("question", q["id"])}
              for q in S.questions]
        self.put("questions.json", self.envelope("questions", ql, count=len(ql)), "The engine's questions: text, status, answer and the evidence judged for each.")
        th = [{"id": c["id"], "label": c.get("label"), "size": c.get("size"), "cohesion": c.get("cohesion"), "concepts": c.get("concepts"),
               "topics": c.get("topics"), "discoveries": c.get("items"), "html": f"{self.base}/clusters/{c['id']}/"} for c in S.clusters]
        self.put("themes.json", self.envelope("themes", th, count=len(th)), "Embedding clusters, recomputed every run: members, cohesion and distinctive concepts.")

        # changes, so a mirror can sync without re-reading everything
        ch = defaultdict(lambda: {"added": [], "reread": []})
        for it in S.by_date:
            ch[(it.get("added") or it.get("date") or "")[:10]]["added"].append(it["id"])
            if it.get("deepened"):
                ch[str(it["deepened"])[:10]]["reread"].append(it["id"])
        days = [{"date": d, **v} for d, v in sorted(ch.items(), reverse=True) if d][:90]
        self.put("changes.json", self.envelope("changes", days), "What was added or re-read on each day (last 90 days), to sync a copy without re-reading everything.")

        # the graph, three ways
        kinds, preds = Counter(n["kind"] for n in nodes), Counter(e["p"] for e in edges)
        self.put("graph.json", self.envelope("graph", {"nodes": nodes, "edges": edges}, counts={"nodes": dict(kinds), "edges": dict(preds)},
                                             vocabulary={"kinds": {k: d for k, _, d in KINDS}, "predicates": {p: {"from": a, "to": b, "basis": bs, "means": d} for p, a, b, bs, d in PREDICATES},
                                                         "basis": BASIS}),
                 "The whole typed graph: nodes of eight kinds and edges of eleven predicates, each with the basis of its assertion.")
        self.put("graph.jsonld", json.dumps(self.jsonld(nodes), ensure_ascii=False), "The graph as JSON-LD (schema.org plus a small documented vocabulary), for RDF tools.", raw=True)
        buf = io.StringIO()
        w = SafeCSV(buf)
        w.writerow(["id", "kind", "label", "iri", "url"])
        for n in nodes:
            w.writerow([n["id"], n["kind"], n["label"], n["iri"], n.get("url", "")])
        self.put("nodes.csv", buf.getvalue(), "Nodes as CSV (id, kind, label, iri, url), for Neo4j, Gephi or pandas.", raw=True)
        buf = io.StringIO()
        w = SafeCSV(buf)
        w.writerow(["source", "predicate", "target", "basis", "relation", "similarity", "note"])
        for e in edges:
            w.writerow([e["s"], e["p"], e["o"], e["basis"], e.get("relation", ""), e.get("similarity", ""), e.get("note", "")])
        self.put("edges.csv", buf.getvalue(), "Edges as CSV (source, predicate, target, basis, relation, similarity, note).", raw=True)

        self.put("openapi.json", self.openapi(), "An OpenAPI 3.1 description of these endpoints, for client generators and API tools.")
        self.put("index.json", {"api": VERSION, "name": "Discover open knowledge graph", "generated": self.generated, "base": self.api, "docs": f"{self.base}/api/",
                                "license": {"notes": "https://creativecommons.org/licenses/by/4.0/", "sources": f"{self.base}/legal/"},
                                "counts": {"nodes": dict(kinds), "edges": dict(preds)},
                                "endpoints": [{"path": f"{self.api}/{p}", "describes": d} for p, d in self.files]})
        return kinds, preds

    def openapi(self):
        ok = lambda d: {"200": {"description": d, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Envelope"}}}}}
        idp = lambda what: [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}, "description": what}]
        paths = {
            "/index.json": {"get": {"summary": "Catalogue: counts and every endpoint", "responses": {"200": {"description": "catalogue"}}}},
            "/discoveries.json": {"get": {"summary": "All discoveries (compact)", "responses": ok("list")}},
            "/discoveries/{id}.json": {"get": {"summary": "One discovery with its edges and JSON-LD", "parameters": idp("12-character discovery id"), "responses": ok("record")}},
            "/works.json": {"get": {"summary": "The source works", "responses": ok("list")}},
            "/topics.json": {"get": {"summary": "All territories", "responses": ok("list")}},
            "/topics/{id}.json": {"get": {"summary": "One territory", "parameters": idp("topic id"), "responses": ok("record")}},
            "/concepts.json": {"get": {"summary": "All concepts", "responses": ok("list")}},
            "/concepts/{id}.json": {"get": {"summary": "One concept", "parameters": idp("concept slug"), "responses": ok("record")}},
            "/people.json": {"get": {"summary": "All researchers", "responses": ok("list")}},
            "/people/{id}.json": {"get": {"summary": "One researcher", "parameters": idp("OpenAlex author id (A…) or n-<name>"), "responses": ok("record")}},
            "/institutions.json": {"get": {"summary": "Institutions", "responses": ok("list")}},
            "/questions.json": {"get": {"summary": "The engine's questions", "responses": ok("list")}},
            "/themes.json": {"get": {"summary": "Embedding themes", "responses": ok("list")}},
            "/changes.json": {"get": {"summary": "Additions and re-reads by day", "responses": ok("list")}},
            "/graph.json": {"get": {"summary": "The typed graph", "responses": ok("graph")}},
            "/graph.jsonld": {"get": {"summary": "The graph as JSON-LD", "responses": {"200": {"description": "JSON-LD", "content": {"application/ld+json": {}}}}}},
            "/nodes.csv": {"get": {"summary": "Nodes as CSV", "responses": {"200": {"description": "CSV", "content": {"text/csv": {}}}}}},
            "/edges.csv": {"get": {"summary": "Edges as CSV", "responses": {"200": {"description": "CSV", "content": {"text/csv": {}}}}}},
        }
        return {"openapi": "3.1.0", "info": {"title": "Discover open knowledge graph", "version": VERSION,
                                             "description": "Static, read-only, no key. Rebuilt after every engine run. Fields are only added within a version.",
                                             "license": {"name": "CC BY 4.0 (engine notes)", "url": "https://creativecommons.org/licenses/by/4.0/"}},
                "servers": [{"url": self.api}], "paths": paths,
                "components": {"schemas": {"Envelope": {"type": "object", "required": ["api", "kind", "generated", "data"],
                                                        "properties": {"api": {"type": "string"}, "kind": {"type": "string"}, "generated": {"type": "string", "format": "date-time"},
                                                                       "license": {"type": "string"}, "docs": {"type": "string"}, "count": {"type": "integer"}, "data": {}}}}}}

    # ── the documentation page ──
    def docs(self, kinds, preds):
        S = self.S
        size = lambda p: os.path.getsize(os.path.join(S.out, "api", VERSION, p)) if "{" not in p else None
        kb = lambda n: "" if n is None else (f"{n / 1024:.0f} KB" if n < 1048576 else f"{n / 1048576:.1f} MB")
        rows = "".join(f'<tr><td><code>{"<a href=" + chr(34) + "/api/" + VERSION + "/" + p + chr(34) + ">" + E(p) + "</a>" if "{" not in p else E(p)}</code></td>'
                       f'<td class="n nw">{kb(size(p))}</td><td>{E(d)}</td></tr>' for p, d in self.files + [("index.json", "The catalogue: counts and every endpoint.")])
        krows = "".join(f'<tr id="{k}"><td><b>{k}</b></td><td><code>{"ce:" if t == "Note" else "schema:"}{t}</code></td><td class="n">{kinds.get(k, 0):,}</td><td>{E(d)}</td></tr>' for k, t, d in KINDS)
        prows = "".join(f'<tr id="{p}"><td><code>{p}</code></td><td>{a} → {b}</td><td><span class="basis b-{bs}">{bs}</span></td><td class="n">{preds.get(p, 0):,}</td><td>{E(d)}</td></tr>'
                        for p, a, b, bs, d in PREDICATES)
        brows = "".join(f'<li><span class="basis b-{k}">{k}</span> {E(v)}</li>' for k, v in BASIS.items())
        TERMS = [("Note", "Class: the engine's machine-written note on a work (also a schema:CreativeWork)."), ("Link", "Class: one written relationship, with its target, relation and similarity."),
                 ("target", "The discovery a Link points to."), ("relation", "What kind of relationship a Link is; values below."),
                 ("similarity", "Cosine similarity of the two discoveries' embeddings (0–1)."), ("evidenceClass", "The appraised kind of evidence: experiment, observation, theory, review …"),
                 ("evidenceFor", "The discovery was judged evidence for this question."), ("status", "A question's status: open, answered or retired.")]
        terms = "".join(f'<dt id="{k}"><code>ce:{k}</code></dt><dd>{E(d)}</dd>' for k, d in TERMS)
        rc = Counter(e.get("relation") for e in self.edges if e["p"] == "related")
        rels = "".join(f'<li id="{cslug(r)}"><code>ce:{cslug(r)}</code> <span class="muted small">{n} so far</span></li>' for r, n in rc.most_common() if r and cslug(r) not in {k for k, _ in TERMS} | {k for k, *_ in KINDS} | {p for p, *_ in PREDICATES})
        ex_id = S.by_date[0]["id"] if S.by_date else "abc123def456"
        opts = "".join(f'<option value="{p}">{E(p)}</option>' for p in ["index.json"] + [p for p, _ in self.files if "{" not in p])
        A = self.api
        body = f"""<div class="wrap"><div class="pagehead"><div class="kicker">Open data</div><h1>Open knowledge graph &amp; API</h1>
<p class="lede">Everything the engine knows, as a graph you can query from your own code: {sum(kinds.values()):,} nodes and {sum(preds.values()):,} edges, rebuilt after every run.
No key, no sign-up, nothing to install. Every edge says what asserted it, so a model's guess is never dressed up as a fact.</p></div>

<section class="block"><h2>Try it</h2>
<div class="apitry"><label>Endpoint <select id="apiPath">{opts}<option value="discoveries/{ex_id}.json">discoveries/{ex_id}.json</option></select></label>
<button class="btn sm" id="apiGo">Fetch</button> <a class="small" id="apiOpen" href="/api/{VERSION}/index.json">open raw ↗</a></div>
<pre class="apiout" id="apiOut" tabindex="0" aria-live="polite">Choose an endpoint and fetch it.</pre></section>

<section class="block"><h2>Endpoints</h2><p class="note">Base URL <code>{A}/</code>. Plain static files: cache them, mirror them, poll <code>changes.json</code> to stay in sync. Readable from any website (CORS is open).</p>
<div class="tw" tabindex="0"><table class="apitab"><thead><tr><th>Path</th><th class="n">Size</th><th>Contents</th></tr></thead><tbody>{rows}</tbody></table></div>
<p class="small muted">JSON responses share one envelope: <code>api</code>, <code>kind</code>, <code>generated</code>, <code>license</code>, <code>docs</code>, then <code>data</code>. The older flat exports remain on the <a href="/data/">Data</a> page.</p></section>

<section class="block"><h2>The graph model</h2>
<p>The graph separates the engine's <b>note</b> on a source from the <b>work</b> itself. A work is keyed by its DOI, else its arXiv id, else its URL, so two notes about one paper meet at one node and your own data can join on standard identifiers.</p>
<h3>Node kinds</h3><div class="tw" tabindex="0"><table class="apitab"><thead><tr><th>Kind</th><th>Type</th><th class="n">Count</th><th>What it is</th></tr></thead><tbody>{krows}</tbody></table></div>
<h3>Predicates</h3><div class="tw" tabindex="0"><table class="apitab"><thead><tr><th>Predicate</th><th>From → to</th><th>Basis</th><th class="n">Count</th><th>Asserts</th></tr></thead><tbody>{prows}</tbody></table></div>
<h3 id="basis">Basis: what asserted an edge</h3><ul class="plain bases">{brows}</ul>
<h3 id="vocabulary">JSON-LD vocabulary</h3><p class="note">The JSON-LD uses schema.org wherever it has a term, and these where it does not. Each term's IRI is <code>{self.base}/api/#term</code>, an anchor on this page.</p>
<dl class="facts vocab">{terms}</dl>
<p class="note">Relations the linking model has written so far, used as values of <code>ce:relation</code>:</p><ul class="plain bases">{rels}</ul>
<p class="note">Filter on <code>basis</code> to keep only what you trust: for instance, drop <code>model</code> edges to see only what embeddings and metadata say, or keep <code>close_to</code> out of anything you publish, since it marks pairs no one has read together yet.</p></section>

<section class="block"><h2>Examples</h2><div class="cols2">
<div><h3>Shell</h3><pre class="code" tabindex="0">curl -s {A}/discoveries/{ex_id}.json \\
  | jq '.data.edges.out[] | select(.basis != "embedding")'</pre>
<h3>Python, standard library only</h3><pre class="code" tabindex="0">import json, urllib.request
g = json.load(urllib.request.urlopen("{A}/graph.json"))["data"]
contradicts = [e for e in g["edges"]
               if e.get("relation") == "contradicts"]</pre></div>
<div><h3>networkx</h3><pre class="code" tabindex="0">import pandas as pd, networkx as nx
e = pd.read_csv("{A}/edges.csv")
G = nx.from_pandas_edgelist(e, "source", "target",
        edge_attr=True, create_using=nx.MultiDiGraph)</pre>
<h3>RDF and SPARQL (rdflib)</h3><pre class="code" tabindex="0">from rdflib import Graph
g = Graph().parse("{A}/graph.jsonld", format="json-ld")
q = 'SELECT ?n WHERE {{ ?n a &lt;https://schema.org/Question&gt; }}'
print(len(list(g.query(q))))</pre>
<h3>JavaScript, from any page</h3><pre class="code" tabindex="0">const r = await fetch("{A}/topics.json");
const {{ data }} = await r.json();</pre></div></div></section>

<section class="block"><h2>Terms and stability</h2><ul>
<li><b>Licence.</b> The engine's notes and the graph built from them are <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>: reuse them with credit to Discover and a link. Works keep their authors' rights and their metadata sources' terms (<a href="/legal/">Legal</a>).</li>
<li><b>Machine-written.</b> Notes and <code>model</code> edges come from language models and can be wrong. Each discovery carries its claim check, evidence class and the models used; cite the works, not the notes.</li>
<li><b>Stable ids.</b> A discovery's id is a hash of its source URL and never changes. Concept ids are slugs; theme ids can change as themes are recomputed.</li>
<li><b>Versioning.</b> Within <code>{VERSION}</code>, fields and files are only added. Anything that would break a reader moves to a new version, with the old one kept for at least 90 days.</li>
<li><b>Be gentle.</b> The files change at most a few times a day; poll <code>changes.json</code> rather than everything.</li></ul></section>
<p class="small muted">Discovery pages also carry the same description as embedded JSON-LD, so search engines and citation tools can read it.</p></div>"""
        S.page("api/index.html", "Open knowledge graph & API", body, active="/methods/", desc="Discover's knowledge graph as open, static JSON, JSON-LD and CSV, with no key.",
               scripts='<script src="/assets/api.js" defer></script>')


def build(site):
    kg = OpenKG(site)
    kinds, preds = kg.build()
    kg.docs(kinds, preds)
    return kg


def item_jsonld(site, it):
    """The embedded JSON-LD for one discovery page."""
    kg = OpenKG(site)
    return {"@context": kg.context(), **kg.ld_discovery(it)}
