"""Corpus analytics computed each run (no API calls): nearest neighbours, thematic
clusters, network centrality and similarity structure. Written to data/analysis.json
for the site's Analysis pages."""
import math
import random
from collections import Counter, defaultdict, deque

import numpy as np

from .util import iso, read_json, vec_decode, write_json
from . import linkcheck as LC


def _matrix(corpus, model):
    ids = [it["id"] for it in sorted(corpus.items.values(), key=lambda it: it["added"])
           if it.get("vec") and it.get("embed_model") == model]
    if not ids:
        return ids, np.zeros((0, 1), dtype=np.float32)
    V = np.vstack([vec_decode(corpus.items[i]["vec"]) for i in ids]).astype(np.float32)
    V /= np.linalg.norm(V, axis=1, keepdims=True) + 1e-9
    return ids, V


def anchors(corpus, placed, k=3):
    """For each discovery with a note that is not in `placed` (no vector from the current embedding model), the placed
    discoveries to put it beside: those it has a confirmed link to, or else the k it shares most words with (the word
    index, engine/retrieval.py). {id: (how, [placed ids])}, how being "links" or "words"."""
    from . import retrieval as R
    from .recovery import has_note
    placed = [i for i in placed if i in corpus.items]
    todo = [it for it in corpus.items.values() if it["id"] not in set(placed) and has_note(it)]
    if not todo or not placed:
        return {}
    pset = set(placed)
    wv = None
    out = {}
    for it in sorted(todo, key=lambda it: it["id"]):
        linked = sorted({l["id"] for l in LC.confirmed(it)} & pset)
        if linked:
            out[it["id"]] = ("links", linked)
            continue
        if wv is None:
            wv = {i: R.embed(R.text_of(corpus.items[i])) for i in placed}
        q = R.embed(R.text_of(it))
        best = sorted(((R.similarity(q, v), i) for i, v in wv.items()), key=lambda x: (-x[0], x[1]))[:k]
        best = [i for sc, i in best if sc > 0]
        if best:
            out[it["id"]] = ("words", best)
    return out


def place_approx(corpus, cl, item_cluster, placed):
    """A discovery with no vector joins the theme most of its anchors are in (confirmed links, else shared words). It is
    listed after the theme's own members and counted apart, as it was not clustered by meaning. Returns {id: how}."""
    approx = {}
    byid = {c["id"]: c for c in cl if isinstance(c.get("items"), list)}
    for iid, (how, near) in anchors(corpus, placed).items():
        votes = Counter(item_cluster[i] for i in near if i in item_cluster)
        if votes and iid not in item_cluster:
            cid = min(votes, key=lambda c: (-votes[c], c))
            if cid in byid:
                item_cluster[iid] = cid
                byid[cid]["items"].append(iid)
                byid[cid]["approx"] = byid[cid].get("approx", 0) + 1
                byid[cid]["size"] += 1
                approx[iid] = how
    return approx


def neighbours(ids, V, k=8):
    out, n = {}, len(ids)
    kk = min(k, n - 1)
    if kk <= 0:
        return out
    for s in range(0, n, 1000):
        S = V[s : s + 1000] @ V.T
        for r in range(S.shape[0]):
            S[r, s + r] = -9
        top = np.argpartition(-S, kk - 1, axis=1)[:, :kk]
        for r in range(S.shape[0]):
            order = top[r][np.argsort(-S[r, top[r]])]
            out[ids[s + r]] = [[ids[j], round(float(S[r, j]), 3)] for j in order]
    return out


def kmeans(V, k, init_idx, iters=40, seed=3):
    rng = np.random.default_rng(seed)
    n = len(V)
    C = list(V[i] for i in init_idx[:k])
    while len(C) < k:  # k-means++ for any remaining seeds
        d = 1 - np.max(np.vstack(C) @ V.T, axis=0) if C else np.ones(n)
        d = np.clip(d, 0, None) ** 2
        C.append(V[rng.choice(n, p=d / d.sum())] if d.sum() > 0 else V[rng.integers(n)])
    C = np.vstack(C)
    for _ in range(iters):
        lab = np.argmax(V @ C.T, axis=1)
        newC = np.vstack([V[lab == j].mean(0) if np.any(lab == j) else C[j] for j in range(k)])
        newC /= np.linalg.norm(newC, axis=1, keepdims=True) + 1e-9
        if np.allclose(newC, C, atol=1e-5):
            break
        C = newC
    return np.argmax(V @ C.T, axis=1), C


def clusters(corpus, ids, V, prev):
    n = len(ids)
    if n < 6:
        return [], {}
    k = int(max(2, min(24, round(math.sqrt(n / 2)))))
    pos = {i: j for j, i in enumerate(ids)}
    # Warm start from last run's representatives so cluster identities stay stable.
    init = [pos[c["rep"]] for c in prev if c.get("rep") in pos]
    lab, C = kmeans(V, k, init)
    groups = defaultdict(list)
    for j, c in enumerate(lab):
        groups[int(c)].append(j)
    # c-TF-IDF over concepts names each cluster by what is distinctive in it.
    df = Counter()
    cc = {}
    for c, js in groups.items():
        cnt = Counter(x for j in js for x in corpus.items[ids[j]].get("concepts", []))
        cc[c] = cnt
        df.update(cnt.keys())
    out, item_cluster = [], {}
    for rank, (c, js) in enumerate(sorted(groups.items(), key=lambda kv: -len(kv[1]))):
        sims = V[js] @ C[c]
        score = {x: (v / len(js)) * math.log((1 + len(groups)) / df[x]) for x, v in cc[c].items()}
        top = [x for x, _ in sorted(score.items(), key=lambda kv: -kv[1])[:6]]
        topics = Counter(corpus.items[ids[j]]["topic"] for j in js)
        cid = f"k{rank}"
        members = [ids[j] for j in np.array(js)[np.argsort(-sims)]]
        for i in members:
            item_cluster[i] = cid
        out.append({
            "id": cid, "size": len(js), "label": " · ".join(top[:2]) or f"cluster {rank + 1}",
            "concepts": top, "topics": dict(topics), "rep": members[0],
            "cohesion": round(float(sims.mean()), 3), "items": members,
        })
    return out, item_cluster


def graph_metrics(corpus):
    items = corpus.items
    adj = defaultdict(set)
    for it in items.values():
        for l in LC.confirmed(it):
            if l["id"] in items and l["id"] != it["id"]:
                adj[it["id"]].add(l["id"])
                adj[l["id"]].add(it["id"])
    nodes = list(items)
    n = len(nodes)
    deg = {i: len(adj[i]) for i in nodes}
    m = sum(deg.values()) // 2
    # PageRank (undirected, damping 0.85).
    pr = {i: 1 / n for i in nodes} if n else {}
    for _ in range(50):
        nxt = {i: (1 - 0.85) / n for i in nodes}
        dangling = sum(pr[i] for i in nodes if not adj[i])
        for i in nodes:
            if adj[i]:
                share = 0.85 * pr[i] / len(adj[i])
                for j in adj[i]:
                    nxt[j] += share
        for i in nodes:
            nxt[i] += 0.85 * dangling / n
        pr = nxt
    # Betweenness (Brandes), sampled sources for large graphs.
    bc = dict.fromkeys(nodes, 0.0)
    srcs = nodes if n <= 400 else random.Random(1).sample(nodes, 400)
    for s in srcs:
        stack, pred, sigma, dist = [], defaultdict(list), defaultdict(int), {s: 0}
        sigma[s] = 1
        q = deque([s])
        while q:
            v = q.popleft()
            stack.append(v)
            for w in adj[v]:
                if w not in dist:
                    dist[w] = dist[v] + 1
                    q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    pred[w].append(v)
        delta = defaultdict(float)
        while stack:
            w = stack.pop()
            for v in pred[w]:
                delta[v] += sigma[v] / sigma[w] * (1 + delta[w])
            if w != s:
                bc[w] += delta[w]
    norm = ((n - 1) * (n - 2)) or 1
    scale = n / len(srcs) if srcs else 1
    bc = {i: v * scale / norm for i, v in bc.items()}
    # Components and local clustering.
    seen, comps = set(), []
    for i in nodes:
        if i in seen:
            continue
        size, q = 0, deque([i])
        seen.add(i)
        while q:
            v = q.popleft()
            size += 1
            for w in adj[v]:
                if w not in seen:
                    seen.add(w)
                    q.append(w)
        comps.append(size)
    cl = []
    for i in nodes:
        nb = list(adj[i])
        if len(nb) >= 2:
            tri = sum(1 for a in range(len(nb)) for b in range(a + 1, len(nb)) if nb[b] in adj[nb[a]])
            cl.append(tri / (len(nb) * (len(nb) - 1) / 2))
    r = lambda d: {k: round(v, 5) for k, v in d.items() if v}
    return {
        "nodes": n, "edges": m, "density": round(2 * m / (n * (n - 1)), 5) if n > 1 else 0,
        "mean_degree": round(2 * m / n, 3) if n else 0, "clustering": round(sum(cl) / len(cl), 3) if cl else 0,
        "components": sorted(comps, reverse=True), "isolates": sum(1 for i in nodes if not adj[i]),
        "degree": {k: v for k, v in deg.items() if v}, "pagerank": r(pr), "betweenness": r(bc),
    }


def similarity(corpus, ids, V):
    bins = [0] * 20
    n = len(ids)
    if n >= 2:
        rng = np.random.default_rng(5)
        a = rng.integers(0, n, 20000)
        b = rng.integers(0, n, 20000)
        keep = a != b
        s = np.clip((V[a[keep]] * V[b[keep]]).sum(1), 0, 0.9999)
        for x in s:
            bins[int(x * 20)] += 1
    lbins = [0] * 20
    for it in corpus.items.values():
        for l in LC.confirmed(it):
            if not l.get("back") and l.get("score") is not None:
                lbins[min(19, max(0, int(l["score"] * 20)))] += 1
    # Topic-to-topic semantic affinity: cosine between topic centroids.
    tops = sorted({corpus.items[i]["topic"] for i in ids})
    cent = {}
    for t in tops:
        js = [j for j, i in enumerate(ids) if corpus.items[i]["topic"] == t]
        c = V[js].mean(0)
        cent[t] = c / (np.linalg.norm(c) + 1e-9)
    aff = {a: {b: round(float(cent[a] @ cent[b]), 3) for b in tops} for a in tops}
    return {"pairs": bins, "links": lbins, "topic_affinity": aff}


def across(corpus, ids, V, per_pair=8, per_item=4, floor=0.25):
    """Cross-topic exploration: for each pair of topics, the discoveries that read most alike across the divide
    (whether or not a link was written), and for each discovery, its closest match in each other topic."""
    pairs, best = {}, {}
    if len(ids) < 2:
        return {"pairs": pairs, "items": best}
    topic = [corpus.items[i]["topic"] for i in ids]
    linked = {(it["id"], l["id"]) for it in corpus.items.values() for l in it.get("links", [])}
    S = V @ V.T
    by = defaultdict(list)
    for j, t in enumerate(topic):
        by[t].append(j)
    tops = sorted(by)
    for x, a in enumerate(tops):
        for b in tops[x + 1:]:
            A, B = np.array(by[a]), np.array(by[b])
            sub = S[np.ix_(A, B)]
            flat = np.argsort(-sub, axis=None)[: per_pair * 3]
            out, used = [], Counter()
            for f in flat:
                r, c = divmod(int(f), sub.shape[1])
                s = float(sub[r, c])
                ia, ib = ids[A[r]], ids[B[c]]
                if s < floor or used[ia] >= 2 or used[ib] >= 2:  # keep the list varied: no discovery more than twice
                    continue
                used[ia] += 1
                used[ib] += 1
                out.append([ia, ib, round(s, 3), (ia, ib) in linked or (ib, ia) in linked])
                if len(out) >= per_pair:
                    break
            pairs[f"{a}|{b}"] = out
    for j, i in enumerate(ids):
        row = []
        for t in tops:
            if t == topic[j]:
                continue
            k = max(by[t], key=lambda k: S[j, k])
            if S[j, k] >= floor:
                row.append([ids[k], round(float(S[j, k]), 3)])
        best[i] = sorted(row, key=lambda r: -r[1])[:per_item]
    return {"pairs": pairs, "items": best}


def outliers(ids, V, nb, k=12):
    """Discoveries furthest from everything else: candidates for genuinely new territory."""
    if len(ids) < 4:
        return []
    iso_score = {i: 1 - (sum(s for _, s in nb.get(i, [])[:3]) / max(1, len(nb.get(i, [])[:3]))) for i in ids}
    return [[i, round(v, 3)] for i, v in sorted(iso_score.items(), key=lambda kv: -kv[1])[:k]]


def analyse(corpus, model, path):
    """Recompute and write the analysis. The last one is kept, unwritten, while `model` covers fewer discoveries than
    it did: no embeddings at all this run, or a change of embedding model whose migration is still under way. An
    outage never replaces a full analysis with an empty one."""
    prev = read_json(path, {}) or {}
    ids, V = _matrix(corpus, model)
    if prev.get("n") and len(ids) < prev["n"] and (not ids or prev.get("model") != model):
        print(f"analysis: kept the last one ({prev['n']} discoveries, {prev.get('model')}); {model} covers {len(ids)}")
        cl, ic = prev.get("clusters") or [], dict(prev.get("item_cluster") or {})
        for iid in prev.get("approx") or {}:  # last run's guesses go; they are made again below
            cid = ic.pop(iid, None)
            for c in cl:
                if c["id"] == cid and iid in c.get("items", []):
                    c["items"].remove(iid)
                    c["size"] -= 1
                    c["approx"] = c.get("approx", 1) - 1
        members = [i for c in cl for i in c.get("items", []) if i in corpus.items]
        approx = place_approx(corpus, cl, ic, members) if members else {}
        if not approx and not prev.get("approx"):
            return {**prev, "kept": True}   # nothing to place: the last analysis stays exactly as it was
        kept = {**prev, "clusters": cl, "item_cluster": ic, "approx": approx}
        write_json(path, kept)
        return {**kept, "kept": True}
    nb = neighbours(ids, V)
    cl, item_cluster = clusters(corpus, ids, V, prev.get("clusters", []) if prev.get("model") == model else [])
    approx = place_approx(corpus, cl, item_cluster, ids)
    out = {
        "updated": iso(), "model": model, "n": len(ids),
        "neighbours": nb, "clusters": cl, "item_cluster": item_cluster, "approx": approx,
        "graph": graph_metrics(corpus), "similarity": similarity(corpus, ids, V) if ids else {},
        "outliers": outliers(ids, V, nb),
        "across": across(corpus, ids, V),
    }
    write_json(path, out)
    return out
