"""Fake sources for offline test runs (`python -m engine.run --mock`)."""
import random

WORDS = ("swarm signal lattice resonance entropy network fractal spectrum orbit crystal memory "
         "feedback symmetry turbulence harmony scaling neuron galaxy phonon topology plasma").split()


def gather_mock(cfg, queries, allow=lambda j, t: True, feeds=True):
    out = []
    for qd in queries:
        jobs = ["arxiv", "oalex"] + [j for j in ("hn", "wiki", "gh", "hf") if (j != "wiki" or qd.get("question")) and (j not in ("gh", "hf") or not qd.get("question"))
                                    and allow(j, qd["topic"])]
        rnd = random.Random(qd["q"] + str(random.random()))
        # Some queries are "good": they surface coherent material that connects.
        quality = random.Random(qd["q"]).random()
        core = random.Random(qd["topic"]).sample(WORDS, 5)
        for k in range(4):
            w = rnd.sample(core, 3) if rnd.random() < quality else rnd.sample(WORDS, 3)
            title = f"{w[0].title()} {w[1]} reveals hidden {w[2]} ({qd['q']})"
            out.append({
                "url": f"https://example.org/{qd['topic']}/{'-'.join(w)}-{rnd.randint(0, 10**6)}",
                "title": title,
                "text": f"Researchers studied {w[0]} and {w[1]} and found unexpected {w[2]} structure. " * 3,
                "job": (job := rnd.choice(jobs)), "source": {"arxiv": "arXiv", "oalex": "OpenAlex", "hn": "Hacker News", "wiki": "Wikipedia", "gh": "GitHub", "hf": "Hugging Face"}[job],
                "published": "2026-12-01",
                "meta": {"authors": [rnd.choice(["A. Rivera", "B. Chen", "C. Okafor", "D. Lindqvist", "E. Moreau", "F. Tanaka"]) for _ in range(rnd.randint(1, 4))],
                         "arxiv_id": f"2612.{rnd.randint(10000, 99999)}", "categories": [rnd.choice(["cs.SD", "cs.LG", "physics.geo-ph", "nlin.AO"])]},
                **({"meta": {"authors": ["H. Mock"], "doi": f"10.9999/mock.{rnd.randint(0, 10**6)}", "venue": "Journal of Mock Results", "cited_by": rnd.randint(0, 40),
                             "authority": {"found": True, "source": "OpenAlex", "matched_by": "search", "status": "published", "venue": "Journal of Mock Results",
                                           "venue_type": "journal", "cited_by": 7, "checked": "2026-12-07"}}} if job == "oalex" else {}),
                "topic": qd["topic"], "query": qd["q"], "question": qd.get("question"), "arm": qd.get("arm"), "pull": qd.get("pull"),
            })
            if job == "gh":
                out[-1].update(mock_repo(rnd, w, out[-1]["url"]))
            elif job == "hf":
                out[-1].update(mock_hf(rnd, w, out[-1]["url"]))
    return out


MAKERS = ["octo-lab", "rivera-a", "bchen", "okafor-dev", "lindqvist", "moreau-e"]


def mock_repo(rnd, w, url):
    owner = rnd.choice(MAKERS)
    full = f"{owner}/{w[0]}-{w[1]}-{url.rsplit('-', 1)[-1]}"
    desc = f"A {w[0]} toolkit for {w[1]} and {w[2]} experiments"
    readme = (f"## Overview\n{desc}. It reproduces the {w[1]} results of the paper and adds a {w[2]} benchmark.\n\n"
              f"## Results\nOn the {w[2]} benchmark it is 12% faster than the reference implementation.")
    meta = {"github": full, "owner": owner, "owner_type": "Organization" if owner == "octo-lab" else "User", "description": desc,
            "stars": rnd.randint(10, 900), "language": "Python", "topics": [w[0], w[1]], "license": "MIT",
            "created": "2026-10-01", "pushed": "2026-12-01", "authors": [owner], "papers": {"arxiv": ["2612.00001"]}}
    # (makers are looked up at reading, as for a real project)
    text = f"DESCRIPTION\n{desc}\n\nREADME (selected sections)\n{readme}"
    return {"url": f"https://github.com/{full}", "title": f"{full}: {desc}", "text": text, "meta": meta,
            "_reading": text, "published": "2026-10-01"}



def mock_hf(rnd, w, url):
    owner = rnd.choice(["hub-lab", "rivera-a", "okafor-dev"])
    kind = rnd.choice(["model", "dataset"])
    rid = f"{owner}/{w[0]}-{w[1]}-{url.rsplit('-', 1)[-1]}"
    desc = f"A {w[0]} {'dataset' if kind == 'dataset' else 'model'} for {w[1]} and {w[2]}"
    card = f"## Model description\n{desc}. Trained on public {w[2]} recordings.\n\n## Evaluation\nIt reaches 81% accuracy on the {w[1]} test set."
    meta = {"hf": rid, "hf_kind": kind, "owner": owner, "description": desc, "likes": rnd.randint(5, 400), "downloads": rnd.randint(10, 9000),
            "pipeline": None if kind == "dataset" else "audio-classification", "license": "apache-2.0", "created": "2026-09-15", "pushed": "2026-11-20",
            "topics": [w[0]], "papers": {"arxiv": ["2612.00001"]}, "authors": [owner],
            "makers": [{"login": owner, "type": None, "role": "owner", "host": "huggingface"}]}
    text = f"DESCRIPTION\n{desc}\n\n{'DATASET' if kind == 'dataset' else 'MODEL'} CARD (selected sections)\n{card}"
    return {"url": f"https://huggingface.co/{'datasets/' if kind == 'dataset' else ''}{rid}", "title": f"{rid}: {desc}", "text": text,
            "meta": meta, "_reading": text, "published": "2026-09-15"}
