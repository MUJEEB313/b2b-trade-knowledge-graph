"""Plain-language explainer PDF of the approach (docs/approach_explained.pdf). Needs reportlab: python tools/make_pdf.py"""
import csv
import json
import math
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "approach_explained.pdf"
er = json.loads((ROOT / "eval/er_metrics.json").read_text())
hs = json.loads((ROOT / "eval/hs_metrics.json").read_text())
load = json.loads((ROOT / "eval/load_report.json").read_text())
n_links = sum(load["relationships"].values())
n_off = load["nodes"]["Company"] - er["companies"]
T3 = ROOT / "eval/task3"
checks = json.loads((T3 / "checks.json").read_text())
timings = json.loads((T3 / "timings.json").read_text())


def rows(name):
    with open(T3 / f"{name}.csv", newline="") as f:
        return list(csv.DictReader(f))


t3a, t3b, t3b_cat, t3c, t3d, t3d_buyer = (rows(n) for n in ["3a", "3b", "3b_by_category", "3c", "3d", "3d_buyer"])
b_off = sum(r["on_platform"] == "False" for r in t3b)
yijia = next(r for r in t3c if r["seller_id"] == "ENT-04013")
slowest = max(t["median_warm_ms"] for t in timings.values())
T4 = ROOT / "eval/task4"
m4 = json.loads((T4 / "metrics.json").read_text())
ours, rand, pop = (m4["all_rfqs"][k]["hit@10"] for k in ["our ranking, tuned weights (kg/matcher.py)", "random order",
                                                          "popularity (most shipments of the HS code)"])
held_out = m4["test_split"]["test / tuned"]["hit@10"]
s5 = json.loads((ROOT / "eval/task5/summary.json").read_text())
n_tests = len({row["test"].split(" · ")[0] for row in s5})            # 8 questions + 5 requests + 3 supplier checks
slowest5 = math.ceil(max(row["ms"] for row in s5) / 100) / 10       # round up: "under 0.4 s" must be true
with open(T4 / "RFQ-0052.csv", newline="") as f:
    rfq52 = list(csv.DictReader(f))
per100 = lambda x: f"{x * 100:.0f}"

FONT_DIR = "/usr/share/fonts/truetype/dejavu/"
pdfmetrics.registerFont(TTFont("DV", FONT_DIR + "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("DV-B", FONT_DIR + "DejaVuSans-Bold.ttf"))
pdfmetrics.registerFont(TTFont("DV-I", FONT_DIR + "DejaVuSans-Oblique.ttf"))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-B")

BLUE, GREEN, GREY, INK, SOFT = colors.HexColor("#2f6fdf"), colors.HexColor("#2e9e6a"), colors.HexColor("#6b7785"), \
    colors.HexColor("#1f2933"), colors.HexColor("#eef3fb")
S = {
    "title": ParagraphStyle("title", fontName="DV-B", fontSize=26, leading=32, textColor=INK, spaceAfter=10),
    "subtitle": ParagraphStyle("subtitle", fontName="DV", fontSize=13.5, leading=19, textColor=GREY, spaceAfter=18),
    "h1": ParagraphStyle("h1", fontName="DV-B", fontSize=17, leading=22, textColor=BLUE, spaceBefore=6, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName="DV-B", fontSize=12.5, leading=17, textColor=INK, spaceBefore=8, spaceAfter=4),
    "body": ParagraphStyle("body", fontName="DV", fontSize=10.3, leading=15.2, textColor=INK, spaceAfter=6),
    "bullet": ParagraphStyle("bullet", fontName="DV", fontSize=10.3, leading=15, textColor=INK, leftIndent=14,
                             bulletIndent=3, spaceAfter=2.5),
    "cell": ParagraphStyle("cell", fontName="DV", fontSize=9.2, leading=12.4, textColor=INK),
    "cellb": ParagraphStyle("cellb", fontName="DV-B", fontSize=9.2, leading=12.4, textColor=colors.white),
    "caption": ParagraphStyle("caption", fontName="DV-I", fontSize=8.8, leading=12, textColor=GREY, alignment=TA_CENTER,
                              spaceBefore=3, spaceAfter=10),
    "box": ParagraphStyle("box", fontName="DV", fontSize=10.3, leading=15, textColor=INK),
}


def P(text, style="body"):
    return Paragraph(text, S[style])


def bullets(items):
    return [Paragraph(t, S["bullet"], bulletText="•") for t in items]


def table(rows, widths, header=True):
    data = [[Paragraph(str(c), S["cellb"] if (header and i == 0) else S["cell"]) for c in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4.5),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5), ("LEFTPADDING", (0, 0), (-1, -1), 6),
             ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5dce4"))]
    if header:
        style += [("BACKGROUND", (0, 0), (-1, 0), BLUE)]
    style += [("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f6f8fb")) for i in range(2 if header else 1, len(rows), 2)]
    t.setStyle(TableStyle(style))
    return t


def callout(text, colour=SOFT, border=BLUE):
    t = Table([[Paragraph(text, S["box"])]], colWidths=[16.6 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colour), ("LINEBEFORE", (0, 0), (0, -1), 3, border),
                           ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    return t


def picture(path, width_cm, caption):
    img = Image(str(path))
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth, img.drawHeight = width_cm * cm, width_cm * cm * ratio
    return KeepTogether([img, P(caption, "caption")])


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("DV", 8)
    canvas.setFillColor(GREY)
    canvas.drawString(2 * cm, 1.2 * cm, "Building a trade knowledge graph: the approach in plain language")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, f"Page {doc.page}")
    canvas.restoreState()


pct = lambda x: f"{x * 100:.0f}%"
story = []

# ------------------------------------------------------------------ cover
story += [
    Spacer(1, 0.6 * cm),
    P("Building a Trade Knowledge Graph", "title"),
    P("How we approached the B2B trade assignment, explained without code or technical background", "subtitle"),
    callout(
        "<b>In one paragraph.</b> A trading platform has messy records about companies, products and shipments. "
        "We turned them into one clean, connected <b>map of world trade</b>: who sells what, who buys from whom, "
        "and where goods travel. On top of that map we answer two business questions: <i>“Which buyer should this "
        "seller talk to next?”</i> and <i>“Who can supply what this buyer needs?”</i>, and built an assistant that "
        "answers buyers in plain language without ever making up a supplier, a price or a certificate."),
    Spacer(1, 0.3 * cm),
    picture(ROOT / "docs/approach_flow.png", 16.6, "The seven steps, all done: the data foundation, the map, the business questions, the request matching and, on top of them, the assistant."),
    Spacer(1, 0.4 * cm),
    table([
        ["Step", "Result"],
        ["Raw records cleaned", "70 ways of writing country names reduced to 19 real countries; 26 units of measure to 5"],
        ["Duplicate companies found", f"{er['registrations']:,} sign-ups turn out to be {er['companies']:,} real companies "
                                      f"({pct(er['precision'])} of merges correct, {pct(er['recall'])} of duplicates found)"],
        ["Products given customs codes", f"{hs['product_hs_labels_correct']} out of {hs['product_hs_labels_total']} test products correct"],
        ["Knowledge graph built", f"{sum(load['nodes'].values()):,} items and {n_links:,} connections, rebuilt in under a minute"],
        ["Business questions answered", f"4 of 4, each answered in under {slowest / 1000:.1f} seconds"],
        ["Buyer requests matched", f"In {per100(ours)} of 100 past requests, a seller who really answered is in our top 10"],
        ["Sourcing assistant built", f"All {n_tests} test cases from the assignment answered, each in under {slowest5:.1f} seconds, "
                                     "at no cost per question"],
    ], [5 * cm, 11.6 * cm]),
    PageBreak(),
]

# ------------------------------------------------------------------ 1 the assignment
story += [
    P("1. The assignment in plain words", "h1"),
    P("Imagine a website where businesses from different countries buy and sell goods in bulk: frozen shrimp from India, "
      "tyres from China, marble from Turkey, diamonds from New Delhi. The company running it wants software that "
      "helps both sides:"),
    *bullets(["<b>Sellers</b> want to know <i>who they should talk to next</i>: which buyers are likely to want their goods.",
              "<b>Buyers</b> want to know <i>who can supply what they need</i>, from which country, with which certificates, at what price."]),
    P("To do this, we were given six sets of records. All of them are invented for the exercise, but they are messy in "
      "exactly the way real trade data is messy."),
    table([
        ["Records", "How many", "What they are"],
        ["Company sign-ups", "5,020", "Companies that registered on the platform. Some registered more than once, under different names."],
        ["Product listings", "5,399", "What sellers offer, in their own words (“Export Quality SS tiffin boxes | Turkey Origin”)."],
        ["Shipment records", "50,173", "Two years of customs-style records of goods crossing borders: who sent what to whom, how much, how valuable."],
        ["Buyer requests (RFQs)", "500", "Buyers describing what they want, in free text (“need 420 tons of halal frozen beef, CIF Pasir Gudang”)."],
        ["Platform activity", "26,041", "Who viewed, chatted with or sent a quotation to whom."],
        ["Product code list", "68", "The official customs codes for the products in this dataset."],
    ], [3.6 * cm, 1.9 * cm, 11.1 * cm]),
    P("What we must deliver, and how much each part counts:", "h2"),
    table([
        ["Part", "Weight", "In plain words"],
        ["1. Design the map", "15%", "Decide what kinds of things the map contains (companies, shipments, products…) and how they connect."],
        ["2. Clean and connect the data", "20%", "Fix the messy records, find duplicate companies, give products their customs codes, and <b>prove</b> how accurate this is."],
        ["3. Business questions", "15%", "Four specific questions, e.g. “which sellers depend on a single buyer for most of their sales?”"],
        ["4. Match buyer requests", "15%", "For a buyer's request, rank the 10 best sellers and explain each choice in one sentence."],
        ["5. AI sourcing assistant", "25%", "A working app: a buyer types a need in plain language and gets matched suppliers, supplier checks and price comparisons."],
        ["Design note", "10%", "Two pages on how this would work at a much larger scale, and what we would do next."],
    ], [4.2 * cm, 1.9 * cm, 10.5 * cm]),
    PageBreak(),
]

# ------------------------------------------------------------------ 2 knowledge graph
story += [
    P("2. What is a knowledge graph?", "h1"),
    P("A knowledge graph is a <b>map made of dots and lines</b>. Each dot is a thing (a company, a shipment, a product, "
      "a country) and each line is a fact about how two things are related (“this company <i>sent</i> this shipment”, "
      "“this shipment <i>arrived at</i> this port”). Think of it as a social network, but for world trade."),
    P("Why not just use spreadsheets? Because the interesting questions are about <b>chains of connections</b>. "
      "“Buyers who import the same goods as my customers, but have never spoken to me” means hopping from a seller to its "
      "buyers, to what they import, to other importers of the same goods. In spreadsheets that is a tangle of look-ups; "
      "in a graph it is simply following the lines."),
    picture(ROOT / "docs/example_graph.png", 15.5,
            "A real piece of our map. One diamond company had signed up twice under two spellings; in the map it is one company. "
            "Its shipment of 5 July 2026 connects it to a buyer in the UAE, a port, a customs code and a product category. "
            "Across the whole map, this company sent 11 shipments to 5 buyers."),
    callout("<b>The key benefit:</b> every answer the system gives can be traced along the lines back to the original records. "
            "That is what makes the answers explainable (“recommended because it shipped this product to your country 14 times "
            "last year”) and trustworthy."),
    PageBreak(),
]

# ------------------------------------------------------------------ 3 why messy
story += [
    P("3. Why the raw data is hard to use", "h1"),
    P("Before anything can be connected, it has to be consistent. These are the main problems we found, all of them "
      "deliberately planted in the exercise:"),
    table([
        ["Problem", "Real example from the data", "Why it matters"],
        ["Many spellings of the same thing", "“UAE”, “U.A.E.”, “Emirates”, “United Arab Emirates”: 70 spellings for 19 countries",
         "A search for “not from China” would miss goods recorded as “PRC”."],
        ["Same company signed up twice", "“Maa Khodiyar Diamonds Industries Pvt Ltd” and “MAA KHODIYAR DIAMONDS INDUSTRIES (P) LTD”",
         "The company's history is split in two; its profile looks half as active as it is."],
        ["Different companies with similar names", "“Al Hamad Wholesale Co.” in Riyadh and “Al Hamad Wholesale Est.” in Jeddah",
         "Merging them would mix two companies' trade and certificates."],
        ["Shipments name companies, not IDs", "“Ravi Knitwear Pvt Ltd, 962, SECTOR 5, LUDHIANA” (address glued to the name)",
         "Each shipment has to be matched to the right company by name alone."],
        ["Some “buyers” are not buyers", "“TO THE ORDER OF ORIENT MERCHANT BANK”, freight forwarders",
         "A bank would appear as the biggest importer on the platform."],
        ["Different units", "KG, KGS, KILOGRAMS, MT, TONS, M/T… 26 spellings for 5 real units",
         "Prices per unit would be off by a factor of 1,000."],
        ["Duplicate shipment records", "The same shipment filed twice, with the date shifted by a day or the value rounded",
         "Trade volumes are double-counted."],
        ["Products described in free text", "“Premium Black tea”, no customs code",
         "Listings can't be linked to what is actually shipped."],
    ], [3.6 * cm, 6.9 * cm, 6.1 * cm]),
    Spacer(1, 0.3 * cm),
    P("4. Our approach, and the rules we follow", "h1"),
    P("We work in seven steps (see the picture on the first page). Steps 1–3 make the data trustworthy, step 4 builds the "
      "map, and steps 5–7 use it. Throughout, we follow a few rules that matter more than any single technique:"),
    *bullets([
        "<b>Never change the original records.</b> Cleaned values are stored next to the originals, so every result can be traced back.",
        "<b>Measure everything.</b> Each automatic decision is checked against examples where the right answer is known.",
        "<b>Test fairly.</b> A method is never graded on the examples it learned from; that would be like marking a student with the exam they practised on.",
        "<b>Read the mistakes.</b> After each test we look at what went wrong. Most improvements in this project came from that.",
        "<b>Prefer “I don't know” to a wrong answer.</b> When the evidence is weak, the system says so instead of guessing.",
    ]),
    PageBreak(),
]

# ------------------------------------------------------------------ 5 step 1
story += [
    P("5. Step 1: Clean up the data (done)", "h1"),
    P("We built small reference lists, like a dictionary that says “U.A.E., UAE and Emirates all mean the United Arab "
      "Emirates”, and applied them to every record. Each list is checked against <b>all</b> the data, so nothing slips through unmatched."),
    table([
        ["What was cleaned", "Before", "After"],
        ["Country names", "70 spellings", "19 countries"],
        ["Port names (e.g. “JNPT”, “Nhava Sheva”, “INNSA”)", "156 spellings", "69 ports"],
        ["Units of measure", "26 spellings", "5 units (kilograms, pieces, square metres, carats, pairs)"],
        ["Certificates (e.g. “ISO-9001 certified”, “ISO 9001:2015”)", "85 spellings", "36 certificates"],
        ["Shipments with a usable customs code", "32,850", "45,093 (and 99.9% after step 3)"],
        ["Duplicate shipment records", "not visible", "500 found and merged (one look-alike kept apart: same paperwork number, but a different shipment a year later)"],
        ["“Buyers” that are banks, “to order” or forwarders", "counted as buyers", "about 1,700 shipment records set aside as non-buyers"],
    ], [7.2 * cm, 3.2 * cm, 6.2 * cm]),
    Spacer(1, 0.2 * cm),
    callout("<b>A lesson from cleaning.</b> Before cleaning, 36% of shipments seemed to carry goods made in a different country "
            "from the sender (a sign of traders re-selling other people's goods). After cleaning, it is 13%. Most of that "
            "“signal” was just “India” versus “Republic of India”. Messy data doesn't only add noise; it creates false conclusions."),
    Spacer(1, 0.4 * cm),
    P("6. Step 2: Recognise the same company (done)", "h1"),
    P("This is called <b>entity resolution</b>: deciding which records describe the same real company. We approached it the way a "
      "detective would, by weighing clues:"),
    *bullets([
        "<b>Strong clues:</b> same city, same website, same phone number, same company email address.",
        "<b>Name clues:</b> the distinctive “brand” word (<i>Khodiyar</i>, <i>Hengshun</i>), the descriptive words (<i>Motors</i> vs <i>Jewelers</i>), and the legal form (an <i>LLC</i> and an <i>FZE</i> with the same name are usually different companies).",
        "<b>Clues against:</b> two <i>different</i> websites or cities count against a match. A missing website counts as no evidence either way.",
    ]),
    P("We were given 200 example pairs with the correct answer (“same company” or “different”). The computer learned from "
      "them how much each clue should count. To grade it fairly, we hid one fifth of the examples, learned from the rest, "
      "checked the hidden fifth, and repeated this five times so every example was tested once without being seen."),
    PageBreak(),
]

# ------------------------------------------------------------------ step 2 continued
story += [
    table([
        ["Method", "Of the merges it made, how many were right", "Of the real duplicates, how many it found"],
        ["Simple rule: identical names", "76%", "60%"],
        ["Simple rule: same website or phone", "85%", "79%"],
        ["<b>Our method</b> (weighing all clues)", f"<b>{pct(er['precision'])}</b>", f"<b>{pct(er['recall'])}</b>"],
    ], [6.6 * cm, 5 * cm, 5 * cm]),
    Spacer(1, 0.2 * cm),
    P(f"Result: the {er['registrations']:,} sign-ups belong to <b>{er['companies']:,} real companies</b>. The two test companies "
      "from the assignment come out right: the diamond company's two sign-ups are merged, while the 19 sign-ups whose names start "
      "with “Langkawi” stay 17 separate companies instead of collapsing into one."),
    P("Two traps we found by reading the mistakes, and fixed:", "h2"),
    *bullets([
        "<b>Chains.</b> If A looks like B and B looks like C, a naive method puts A, B and C together even if A and C are clearly different. "
        "At first, one “company” grew to 54 sign-ups. We changed the grouping so that a group only grows when <i>most</i> of its members agree. "
        "The largest group is now 4.",
        "<b>Sister companies.</b> “Oasis Motors”, “Oasis Jewelers” and “Oasis Imports” share a brand and a city but are different businesses. "
        "We taught the method to compare the descriptive words separately from the brand. And two sign-ups with "
        "<b>different websites</b> are never merged: “Sunrise Steel” (sunrisesteel.com) and “Sunrise Leather” "
        "(sunriseleather.co.in) are two businesses, even though their names, city and legal form agree.",
    ]),
    P("Connecting shipments to companies", "h2"),
    P("Shipments carry names, not IDs, so each sender and receiver has to be matched to a company. We match exact names first, "
      "then accept only differences that look like <b>recording errors</b>: a typo (“NYYATI” for “Nyati”), a missing space "
      "(“SIALKOTSTAR”), or a name cut off by a form's character limit (“…JOINT STOCK COMPAN”). We do <b>not</b> accept "
      "“similar-looking” names such as “Hill Country Supplies” vs “Hill Country Spices”: those are different companies. "
      "If two companies could fit and nothing tells them apart, we leave the record unmatched rather than guess."),
    *bullets([
        f"<b>{pct(er['party_mentions_linked_to_platform'])}</b> of the senders and receivers in shipments are matched to a company on the platform.",
        f"Most of the rest are companies that never signed up. We keep them as <b>“off-platform” companies</b> ({n_off:,} of them): "
        "these are exactly the new customers a seller might want to contact. Their spellings vary too, so “SHRI SARASWATI TYRES” "
        "and “Shri Saeaswati Tyres” are recognised as one company.",
        "Chinese company names usually start with their city (“<i>Shenzhen</i> Anming Furniture”), and shipping papers often leave it "
        "out. Those names are now matched as well.",
        "We checked 40 of the less obvious matches by hand: 38 clearly right, 2 uncertain, none clearly wrong. "
        "(A first check had found one wrong match; we fixed the rule behind it and checked again.)",
    ]),
    PageBreak(),
]

# ------------------------------------------------------------------ 7 step 3
story += [
    P("7. Step 3: Give every product its customs code (done)", "h1"),
    P("Every traded product has an international customs code, the <b>HS code</b>. It works like a library catalogue number: "
      "<i>030617</i> means “frozen warm-water shrimp”, <i>690721</i> means “porcelain tiles”. The code is what links a seller's "
      "listing (“Premium vannamei shrimp”) to real shipments of that product, so it sits at the heart of the map."),
    P("Product listings have no codes, but 44,000 shipments do, each with a short description written by traders. "
      "Traders and sellers use the same vocabulary, so the computer can <b>learn from the shipments</b> which words go with "
      "which code, then apply that to the listings."),
    P("The hard part: look-alike codes", "h2"),
    P("Some neighbouring codes differ by a single word. The exercise hides several of these on purpose. For them we added "
      "rules taken directly from the official code definitions:"),
    table([
        ["Product", "Looks like", "Correct code because…"],
        ["“Pandalus borealis” shrimp", "ordinary frozen shrimp (030617)", "it's a cold-water species, so 030616"],
        ["Porcelain floor tiles", "ceramic tiles (690722)", "porcelain absorbs almost no water, so 690721"],
        ["Black tea in 100 g packets", "bulk tea (090240)", "packs of 3 kg or less have their own code, 090230"],
        ["Truck tyres", "car tyres (401110)", "bus and lorry tyres are 401120"],
        ["Refined white sugar", "raw sugar (170114)", "refined sugar is 170199"],
    ], [4.4 * cm, 5 * cm, 7.2 * cm]),
    Spacer(1, 0.2 * cm),
    P("We made sure each rule only decides between its own look-alikes. Our first version let the “HDPE” rule turn "
      "“HDPE shopping bags” into HDPE raw plastic, which is a completely different product."),
    P("Results", "h2"),
    *bullets([
        f"<b>{hs['product_hs_labels_correct']} out of {hs['product_hs_labels_total']}</b> test products correct, including the 3 listings that are too vague to classify.",
        f"On product descriptions worded in ways the system has <b>never seen</b>, about <b>9 in 10</b> are correct "
        f"({pct(hs['unseen_description_accuracy'])}; it was {pct(hs['unseen_description_accuracy_model_only'])} before the look-alike rules). "
        "This is the more realistic figure for buyers typing their own words.",
        f"The system says <b>“can't classify”</b> for {hs['products_unmappable']} listings such as “Contact for best price” or "
        "“General merchandise”, instead of inventing a code.",
        "Shipments with a usable code went from 90% to 99.9%. The rest say only “general cargo”, and we leave them unknown on purpose.",
    ]),
    PageBreak(),
]

# ------------------------------------------------------------------ 8 step 4
story += [
    P("8. Step 4: Build the map (done)", "h1"),
    P("With clean, connected records, we loaded everything into a graph database called <b>Neo4j</b>, software designed "
      "to store dots and lines and follow them quickly."),
    table([
        ["What is in the map", "How many"],
        ["Companies (on the platform / off the platform)", f"{load['nodes']['Company']:,} ({er['companies']:,} / {n_off:,})"],
        ["Shipments (after removing duplicates)", f"{load['nodes']['Shipment']:,}"],
        ["Product listings", f"{load['nodes']['Product']:,}"],
        ["Original sign-up records (kept and linked)", f"{load['nodes']['Registration']:,}"],
        ["Buyer requests", f"{load['nodes']['RFQ']:,}"],
        ["Connections between them", f"{n_links:,}"],
    ], [11 * cm, 5.6 * cm]),
    Spacer(1, 0.3 * cm),
    picture(ROOT / "docs/schema.png", 12.8,
            "The design of the map: the kinds of dots (coloured boxes) and the kinds of lines between them. "
            "Dashed lines are summaries the system pre-calculates, for example “this seller supplied that buyer 12 times”."),
    P("Design decisions explained simply", "h2"),
    *bullets([
        "<b>A shipment is its own dot, like a record card,</b> not just a line between two companies. A shipment involves a sender, a receiver, "
        "a product code, two ports and two countries; only a dot can connect to all of them. Ready-made summary lines keep the common questions fast.",
        "<b>Companies that never signed up are still companies</b> in the map, just marked “off-platform”. A buyer is a buyer either way.",
        "<b>Banks and forwarders are kept separately</b>, so they never count as customers.",
        "<b>The original sign-ups are kept</b> and point to the merged company, so every merge can be checked or undone.",
        "<b>The whole map rebuilds from the records in under a minute</b>, and rebuilding it twice gives exactly the same map.",
    ]),
    PageBreak(),
]

# ------------------------------------------------------------------ 9 next steps
story += [
    P("9. Step 5: Ask the map business questions (done)", "h1"),
    P("The assignment asks four questions. Each one is answered by <b>following lines in the map</b>, and each hides a trap "
      "that gives a wrong answer if the question is read too quickly. These are real answers from our map:"),
    table([
        ["The question", "What the map answered", "The trap we avoided"],
        ["<b>a.</b> A buyer wants <b>other suppliers</b> of a product, but not goods made in a certain country",
         f"A UK tyre importer buys mostly Chinese truck tyres. Top alternative: {t3a[0]['seller'].title()} (India), "
         f"{t3a[0]['shipments']} shipments of non-Chinese tyres, {t3a[0]['to_buyer_country']} of them already to the UK.",
         f"“Made in” is not “sent from”. {checks['3a_trap_sellers']} traders outside China (mostly in the UAE) ship only "
         "Chinese-made tyres; a quick filter on the sender's country would have recommended them."],
        ["<b>b.</b> Which buyers import a product category but have <b>never been in touch</b> with a seller on the platform?",
         f"For car parts and tyres: {len(t3b)} buyers, {b_off} of them not on the platform at all (new customers to win) "
         f"and {len(t3b) - b_off} registered but never contacted a seller (customers to wake up).",
         "Banks and “to order” entries are not buyers. Contact counts in both directions: a seller answering the buyer's request counts too."],
        ["<b>c.</b> Which sellers send <b>more than 60%</b> of their sales to a single buyer?",
         f"{checks['3c_sellers']} sellers with at least 5 shipments ({checks['3c_on_platform']} on the platform). Example: "
         f"{yijia['seller']} sends {yijia['top_buyer_share_pct']}% of its exports to {yijia['top_buyer']} (Saudi Arabia).",
         f"The share must be of <b>all</b> sales, including shipments to banks. Counting only known buyers gives "
         f"{checks['3c_naive_sellers'] - checks['3c_sellers']} false alarms. One-off deals don't count as dependence."],
        ["<b>d.</b> Which five companies <b>trade most like</b> a given company?",
         f"For the diamond company of page 3: five other Indian diamond exporters selling to the UAE and the UK. For the UK tyre "
         f"importer: other tyre importers (UK, Saudi Arabia, South Africa, USA, Kenya).",
         "A buyer and its suppliers handle the same goods, but they are partners, not look-alikes. Direction counts: "
         f"{checks['3d_buyer_suppliers_in_results']} suppliers appear in the buyer's list."],
    ], [4.1 * cm, 6.6 * cm, 5.9 * cm]),
    Spacer(1, 0.25 * cm),
    P(f"Every answer comes back in a fraction of a second (the slowest takes about {slowest / 1000:.2f} s), because the map goes "
      "straight to the right starting point and follows only the lines around it, instead of reading every record."),
    callout("<b>Reading the answers made the map better.</b> Looking closely at these results exposed mistakes from step 2 that the "
            "200 test examples had not caught: the same tyre exporter listed twice under two spellings, Chinese suppliers whose city was "
            "missing from the shipping papers, sister companies with different websites merged into one, and “Potea” / “Protea Auto "
            "Spares” kept apart. Each one was fixed at its source and the whole map rebuilt in a few minutes. The accuracy "
            f"score went up too (duplicates found: {pct(er['recall'])})."),
    PageBreak(),
]

story += [
    P("10. Step 6: Match buyer requests to sellers (done)", "h1"),
    P("<b>Reading the request.</b> Buyers write requests in their own words. The system reads out the facts with fixed rules and "
      "the same reference lists used to clean the data, so “BDCGP” and “Chattogram” both become the port of Chittagong. "
      "All 500 requests were read completely, and no certificate or origin condition was missed. For example:"),
    table([
        ["The buyer wrote", "The system understood"],
        ["grey portland cement", "Product: cement, customs code 252329"],
        ["Qty - 9,140 metric tons", "9,140 tonnes (9.14 million kg)"],
        ["Port - BDCGP", "Port of Chittagong, Bangladesh"],
        ["ISO 14001 certification required", "Must hold ISO 14001"],
        ["Prefer Egypt or Turkey origin. United Arab Emirates origin not acceptable.", "Preferred: made in Egypt or Turkey. Not allowed: made in the UAE"],
    ], [8.3 * cm, 8.3 * cm]),
    Spacer(1, 0.2 * cm),
    P("<b>Choosing the sellers.</b> Every seller of the product gets points for six things: it sells this product; it already "
      "ships it to the buyer's country; its goods are made in a preferred country; it holds the required certificates; it ships "
      "enough of it; it is active on the platform. Two rules are strict: goods made in an excluded country never count, and "
      "certified sellers always come first (if there are too few, the list says so). Each reason becomes one sentence, with "
      "the shipment records behind it. The real top answer for this request:"),
    callout(f"<b>1. {rfq52[0]['seller']}</b> ({rfq52[0]['country']}). {rfq52[0]['explanation']}<br/>"
            f"<font size=8.5 color='#6b7785'>Receipts: shipments {', '.join(rfq52[0]['lane_shipments'].split(';'))}</font>",
            colour=colors.HexColor("#eef8f2"), border=GREEN),
    Spacer(1, 0.2 * cm),
    P("<b>Did it work?</b> For 406 past requests we know which sellers actually answered. We <b>rewound the map</b> to the day "
      "each request was posted (no knowledge of later shipments) and asked: would one of those sellers have been on the first "
      "screen of ten?"),
    table([
        ["Way of ordering the sellers", "Requests where a real responder is in the top 10"],
        ["Random order", f"{per100(rand)} of 100"],
        ["Biggest exporters of the product first", f"{per100(pop)} of 100"],
        ["<b>Our ranking</b>", f"<b>{per100(ours)} of 100</b>"],
    ], [10 * cm, 6.6 * cm]),
    Spacer(1, 0.15 * cm),
    P(f"We first set the balance between the six reasons by judgment, then adjusted it using the older 60% of requests only, and "
      f"checked it on the newest 40%, which played no part: {per100(held_out)} of 100 there. One lesson: whether a seller already "
      "ships to the buyer's country is the strongest clue; how many requests it answered in the past says almost nothing."),
    PageBreak(),
]

story += [
    P("11. Step 7: The sourcing assistant (done)", "h1"),
    Table([[
        [P("A small web app on top of the map. A buyer types a need in everyday words and gets suppliers, supplier checks "
           "and prices. It has four screens:"),
         *bullets(["<b>Search:</b> matched suppliers and their products.",
                  "<b>Supplier check:</b> all sign-ups of one company together: trade history, buyers, countries, "
                  "certificates, how responsive it is, and warning signs such as depending on one customer or re-selling "
                  "goods made by others.",
                  "<b>Prices:</b> real shipment prices by country next to the prices sellers advertise, all in the same unit.",
                  "<b>Post a request:</b> the system reads it, the buyer corrects anything misread, then gets matched "
                  "sellers with reasons."])],
        list(picture(ROOT / "docs/app_search.png", 7.2, "The search screen: what the system understood, then each seller "
                     "with a tick or cross for every requirement and the reasons read from the map.")._content),
    ]], colWidths=[8.7 * cm, 7.4 * cm], style=TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                                                          ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                                          ("RIGHTPADDING", (0, 0), (0, -1), 10)])),
    callout("<b>How it is kept honest: no AI writing at all.</b> We chose not to use an AI language model. The buyer's sentence is "
            "read with fixed rules and the reference lists (as in step 6) plus the product-code model from step 3. Every sentence "
            "on screen is a fill-in-the-blanks template whose blanks come from the map, so the assistant has <b>no way</b> to "
            "invent a supplier, a price or a certificate. It costs nothing per question and gives the same answer every time. If "
            "nothing fully matches, it says so, shows the closest alternatives and writes on each row what was relaxed. The "
            "trade-off: unusual wording that the rules don't cover is missed. An AI model could later be added for that first "
            "reading step only.", colour=colors.HexColor("#eef8f2"), border=GREEN),
    Spacer(1, 0.2 * cm),
    table([
        ["Test from the assignment", "Result"],
        ["8 buyer questions", "All read correctly, product code right in 8 of 8. Cold-water and warm-water shrimp, two "
                              "look-alike codes, are told apart"],
        ["5 posted requests", "10 sellers each, every one with its reasons and shipment records"],
        ["3 supplier checks", "A Chinese steel maker flagged: 98% of its sales go to one buyer. A Malaysian trader flagged as "
                              "re-selling pepper it imports. The diamond maker's two sign-ups shown as one company"],
    ], [4.6 * cm, 12 * cm]),
    PageBreak(),
]

# ------------------------------------------------------------------ 10 progress + glossary
story += [
    P("12. Progress", "h1"),
    table([
        ["Part of the assignment", "Weight", "Status"],
        ["Clean and connect the data (step 1–3, with measured accuracy)", "20%", "Done; only packaging into one push-button run is left"],
        ["Design the map (step 4)", "15%", "Done: design, diagram and reasoning"],
        ["Business questions (step 5)", "15%", "Done: four questions with sample answers, answer times and the assumptions behind them"],
        ["Match buyer requests (step 6)", "15%", "Done: request reader, ranking with reasons, tested on 406 past requests"],
        ["AI sourcing assistant (step 7)", "25%", "Done: four screens, all assignment test cases run and saved"],
        ["Design note, write-up, 5-minute demo video", "10%", "Design note and write-up (README) done; demo video next"],
    ], [7.9 * cm, 2.0 * cm, 6.7 * cm]),
    Spacer(1, 0.2 * cm),
    P("All seven steps are built and measured, and the two-page design note explains how the system would grow to 50 million "
      "records with daily updates, how duplicate detection stays correct as new data arrives, what comes next and what was "
      "skipped and why. Only the demo video of up to 5 minutes is left."),
    P("Glossary", "h1"),
    table([
        ["Term", "Meaning"],
        ["Knowledge graph", "A database shaped like a map of dots (things) and lines (relationships)."],
        ["Neo4j", "The graph database software we use to store and search the map."],
        ["HS code", "The international customs code for a type of product, e.g. 870830 for brakes."],
        ["Entity resolution", "Working out which records describe the same real-world company."],
        ["Off-platform company", "A company that appears in shipment records but never signed up on the platform."],
        ["RFQ", "“Request for quotation”: a buyer's written description of what they want to buy."],
        ["Consignee", "The receiver of a shipment, usually the buyer (sometimes a bank or a freight forwarder)."],
        ["Bill of lading (B/L)", "The shipping document for a consignment, with its own reference number."],
        ["Precision", "Of the answers the system gave, the share that were correct."],
        ["Recall", "Of the correct answers that exist, the share the system found."],
        ["Test set", "Examples with known answers, kept aside to grade the system fairly."],
        ["AI language model (LLM)", "Software that reads and writes human language. Deliberately not used here (see step 7)."],
    ], [4.2 * cm, 12.4 * cm]),
]

doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=2.2 * cm, rightMargin=2.2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                        title="Building a Trade Knowledge Graph: the approach in plain language",
                        author="kg-trade project", subject="Plain-language explanation of the B2B trade knowledge graph assignment")
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print("wrote", OUT)
