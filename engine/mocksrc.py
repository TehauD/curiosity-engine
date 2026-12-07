"""Fake sources for offline test runs (`python -m engine.run --mock`)."""
import random

WORDS = ("swarm signal lattice resonance entropy network fractal spectrum orbit crystal memory "
         "feedback symmetry turbulence harmony scaling neuron galaxy phonon topology plasma").split()


def gather_mock(cfg, queries, allow=lambda j, t: True, feeds=True):
    out = []
    for qd in queries:
        jobs = ["arxiv", "oalex"] + [j for j in ("hn", "wiki") if (j != "wiki" or qd.get("question")) and allow(j, qd["topic"])]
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
                "job": (job := rnd.choice(jobs)), "source": {"arxiv": "arXiv", "oalex": "OpenAlex", "hn": "Hacker News", "wiki": "Wikipedia"}[job],
                "published": "2026-12-01",
                "meta": {"authors": [rnd.choice(["A. Rivera", "B. Chen", "C. Okafor", "D. Lindqvist", "E. Moreau", "F. Tanaka"]) for _ in range(rnd.randint(1, 4))],
                         "arxiv_id": f"2612.{rnd.randint(10000, 99999)}", "categories": [rnd.choice(["cs.SD", "cs.LG", "physics.geo-ph", "nlin.AO"])]},
                **({"meta": {"authors": ["H. Mock"], "doi": f"10.9999/mock.{rnd.randint(0, 10**6)}", "venue": "Journal of Mock Results", "cited_by": rnd.randint(0, 40),
                             "authority": {"found": True, "source": "OpenAlex", "matched_by": "search", "status": "published", "venue": "Journal of Mock Results",
                                           "venue_type": "journal", "cited_by": 7, "checked": "2026-12-07"}}} if job == "oalex" else {}),
                "topic": qd["topic"], "query": qd["q"], "question": qd.get("question"), "arm": qd.get("arm"), "pull": qd.get("pull"),
            })
    return out
