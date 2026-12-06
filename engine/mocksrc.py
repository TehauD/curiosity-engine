"""Fake sources for offline test runs (`python -m engine.run --mock`)."""
import random

WORDS = ("swarm signal lattice resonance entropy network fractal spectrum orbit crystal memory "
         "feedback symmetry turbulence harmony scaling neuron galaxy phonon topology plasma").split()


def gather_mock(cfg, queries):
    out = []
    for qd in queries:
        rnd = random.Random(qd["q"] + str(random.random()))
        for k in range(4):
            w = rnd.sample(WORDS, 3)
            title = f"{w[0].title()} {w[1]} reveals hidden {w[2]} ({qd['q']})"
            out.append({
                "url": f"https://example.org/{qd['topic']}/{'-'.join(w)}-{rnd.randint(0, 10**6)}",
                "title": title,
                "text": f"Researchers studied {w[0]} and {w[1]} and found unexpected {w[2]} structure. " * 3,
                "source": rnd.choice(["arXiv", "Hacker News", "Wikipedia"]),
                "published": "2026-12-01",
                "topic": qd["topic"], "query": qd["q"], "question": qd.get("question"),
            })
    return out
