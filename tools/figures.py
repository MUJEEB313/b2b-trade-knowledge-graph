"""Plain-language figures for the explainer PDF."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from pathlib import Path
DOCS = str(Path(__file__).resolve().parents[1] / "docs") + "/"

# ---------------------------------------------------------------- 1. a real example as a mini-map
N = {  # key: (x, y, colour, text)
    "reg1": (0.6, 7.0, "#9aa5b1", "Registration 1\n“Maa Khodiyar Diamonds\nIndustries Pvt Ltd”"),
    "reg2": (0.6, 4.0, "#9aa5b1", "Registration 2\n“MAA KHODIYAR DIAMONDS\nINDUSTRIES (P) LTD”"),
    "co":   (5.2, 5.5, "#2f6fdf", "Company\nMaa Khodiyar Diamonds\n(New Delhi, India)"),
    "ind":  (5.2, 8.3, "#1b9aaa", "Country: India"),
    "prod": (10.0, 7.6, "#2e9e6a", "Product listing\n“Polished diamonds”"),
    "hs":   (10.0, 4.6, "#7a4fd6", "Product code (HS)\n710239: polished diamonds"),
    "cat":  (13.9, 4.6, "#9aa5b1", "Category\nGems & Jewellery"),
    "ship": (5.2, 2.2, "#d64545", "Shipment, 5 Jul 2026\n1,068 carats of cut &\npolished diamonds\nUS$ 2.04 million"),
    "buy":  (10.0, 1.2, "#2f6fdf", "Company (buyer)\nAl Shams Distributors LLC\n(United Arab Emirates)"),
    "port": (5.2, -1.0, "#9aa5b1", "Port: Khalifa Port (UAE)"),
}
E = [("reg1", "co", "is a registration of"), ("reg2", "co", "is a registration of"), ("co", "ind", "is based in"),
     ("co", "prod", "offers"), ("co", "ship", "sent"), ("ship", "buy", "was received by"),
     ("ship", "hs", "contains goods coded"), ("prod", "hs", "is classified as"), ("hs", "cat", "belongs to"),
     ("ship", "port", "arrived at")]
fig, ax = plt.subplots(figsize=(14, 9.5))
boxes = {}
for key, (x, y, colour, text) in N.items():
    boxes[key] = ax.text(x, y, text, fontsize=10.5, ha="center", va="center", color="white", fontweight="bold",
                         linespacing=1.3, zorder=3, bbox=dict(boxstyle="round,pad=0.55", fc=colour, ec="none"))
for a, b, label in E:
    (x1, y1, _, _), (x2, y2, _, _) = N[a], N[b]
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1), zorder=5,
                arrowprops=dict(arrowstyle="-|>", mutation_scale=18, lw=1.7, color="#666", shrinkA=3, shrinkB=3,
                                patchA=boxes[a].get_bbox_patch(), patchB=boxes[b].get_bbox_patch()))
    vertical = abs(x2 - x1) < 0.1
    ax.text((x1 + x2) / 2 + (0.15 if vertical else 0), (y1 + y2) / 2 + (0 if vertical else 0.36), label,
            fontsize=9.5, ha="left" if vertical else "center", va="center", color="#333", style="italic", zorder=4)
ax.text(0.6, 2.75, "Same company, registered twice\nunder two spellings: we merge them", fontsize=9.5,
        color="#2f6fdf", ha="center", va="center", style="italic")
ax.set_xlim(-1.4, 15.4); ax.set_ylim(-1.8, 9.0); ax.axis("off")
fig.savefig(DOCS + "example_graph.png", dpi=170, bbox_inches="tight"); plt.close(fig)

# ---------------------------------------------------------------- 2. the approach as steps
STEPS = [("1", "Clean up\nthe data", True), ("2", "Recognise\nthe same\ncompany", True), ("3", "Give products\ncustoms\ncodes", True),
         ("4", "Build the\nmap (graph)", True), ("5", "Answer\nbusiness\nquestions", True),
         ("6", "Match buyer\nrequests to\nsellers", True), ("7", "AI sourcing\nassistant", False)]
fig, ax = plt.subplots(figsize=(13, 2.9))
w, gap = 1.62, 0.28
for i, (num, text, done) in enumerate(STEPS):
    x = i * (w + gap)
    colour = "#2e9e6a" if done else "#b8c1cc"
    ax.add_patch(FancyBboxPatch((x, 0), w, 1.55, boxstyle="round,pad=0.02,rounding_size=0.12", fc=colour, ec="none"))
    ax.text(x + w / 2, 1.18, f"Step {num}", ha="center", va="center", fontsize=10, color="white", fontweight="bold")
    ax.text(x + w / 2, 0.58, text, ha="center", va="center", fontsize=10, color="white" if done else "#333", linespacing=1.25)
    ax.text(x + w / 2, -0.28, "done" if done else "next", ha="center", fontsize=9.5, color="#2e9e6a" if done else "#888",
            fontweight="bold")
    if i < len(STEPS) - 1:
        ax.annotate("", xy=(x + w + gap - 0.03, 0.78), xytext=(x + w + 0.03, 0.78), arrowprops=dict(arrowstyle="-|>", color="#555", lw=1.5))
ax.set_xlim(-0.1, len(STEPS) * (w + gap)); ax.set_ylim(-0.5, 1.7); ax.axis("off")
fig.savefig(DOCS + "approach_flow.png", dpi=170, bbox_inches="tight"); plt.close(fig)
print("figures saved")
