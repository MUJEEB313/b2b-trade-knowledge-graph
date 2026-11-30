"""AI sourcing assistant POC on the trade knowledge graph.

Run from the repo root:   streamlit run app/streamlit_app.py

Every supplier, number and sentence on screen comes from a graph query (kg/search.py, kg/matcher.py,
kg/prices.py, kg/scorecard.py). No language model generates text, so nothing can be invented.
"""
import sys
from datetime import date
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kg import poc  # noqa: E402
from kg.db import run  # noqa: E402

st.set_page_config(page_title="Sourcing assistant", page_icon="🔎", layout="wide")

EXAMPLES = [
    "Frozen vannamei shrimp suppliers from India that already ship to the United States",
    "HDPE pipe grade resin, Saudi origin, ISO 9001 certified supplier",
    "Brake pads manufacturer with IATF 16949, no China origin",
    "Porcelain floor tiles 600x600 for a project in Saudi Arabia, need suppliers with experience shipping to KSA",
    "Who sells 1121 basmati rice and what is the going price by origin?",
    "Pandalus borealis cold-water shrimp, frozen",
    "Radial car tyres 205/55R16, 2 x 40ft containers to Mombasa",
    "Compare prices for refined white sugar ICUMSA 45 across origins",
]
LEVEL_ICON = {"HIGH": "🔴", "MEDIUM": "🟠", "INFO": "🔵", "OK": "🟢", "UNKNOWN": "⚪"}


def footer(ms):
    st.caption(f"⏱ {ms:,} ms · Language model: none (rules + local HS classifier) · Cost per query: US$0.00")


def money(x):
    return f"US${x / 1e6:,.1f} M" if x >= 1e6 else f"US${x:,.0f}"


def hs_label(code):
    return f"{code} · {poc.hs_codes().get(code, '')}"


def understood_table(request):
    rows = []
    for entry in request["understood"]:
        field, value, words = entry
        rows.append({"field": field, "understood as": value, "from the words": words})
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def show_notes(notes):
    for n in notes:
        st.warning(n, icon="ℹ️")


def seller_cards(sellers):
    """One card per seller: who, which requirements are met, and the explanation read off the graph."""
    for i, r in enumerate(sellers, 1):
        with st.container(border=True):
            kind = (r["type"] or "").lower()
            st.markdown(f"**{i}. {r['name']}** · `{r['entity_id']}` · {poc.countries().get(r['country'], r['country'])}"
                        f" · {kind} · score {r['score']:.3f}")
            if r.get("requirements"):
                st.markdown(" ".join(("✅ " if ok else "❌ ") + name for name, ok in r["requirements"].items()))
            elif "meets_requirements" in r and not r["meets_requirements"]:
                st.markdown("❌ does not meet every requirement (relaxed)")
            st.write(r["explanation"])
            with st.expander("Products, receipts and score details"):
                products = r.get("products") or []
                if products:
                    st.dataframe(pd.DataFrame([{"product": p["id"], "title": p["title"], "origin": p["origin"],
                                                "price min": p["price_min"], "price max": p["price_max"],
                                                "unit": p["unit"]} for p in products]), hide_index=True)
                receipts = r.get("receipts") or r.get("lane_shipments") or []
                if receipts:
                    st.markdown("**Receipts** (IDs in the graph): " + ", ".join(receipts))
                st.markdown("**Score components** (0–1): " +
                            ", ".join(f"{k} {v:.2f}" for k, v in r["components"].items()))
                st.caption(f"Registrations: {', '.join(r['company_ids']) or 'off-platform'} · "
                           f"certifications: {', '.join(r['certifications']) or 'none on record'}")


def price_chart(table, unit):
    """Median shipment price vs median listing price per origin, cheapest first; thin origins left to the table."""
    if "median" not in table:
        return
    keep = table[table.shipments >= 3]
    long = keep.melt(id_vars="country", value_vars=[c for c in ("median", "listing_median") if c in keep],
                     var_name="source", value_name="price").dropna()
    long["source"] = long.source.map({"median": "shipments (median)", "listing_median": "listings (median)"})
    order = keep.sort_values("median").country.tolist()
    chart = alt.Chart(long).mark_bar().encode(
        x=alt.X("country:N", sort=order, title=None, axis=alt.Axis(labelAngle=0)),
        xOffset="source:N",
        y=alt.Y("price:Q", title=f"US$ / {unit}"),
        color=alt.Color("source:N", title=None, legend=alt.Legend(orient="top")),
        tooltip=["country", "source", alt.Tooltip("price:Q", format=".2f")])
    st.altair_chart(chart.properties(height=300))
    thin = table[table.shipments < 3].country.dropna().tolist()
    if thin:
        st.caption(f"Not charted (fewer than 3 shipments): {', '.join(thin)}.")


def price_section(result, hs6):
    if result is None:
        st.info("No HS code, so no prices to compare.")
        return
    show_notes(result["notes"])
    if result["by_origin"].empty:
        return
    unit = result["unit"]
    st.markdown(f"**Unit price by origin, US$ per {unit}** (HS {hs_label(hs6)}; "
                f"{result['shipments_used']:,} shipments)")
    table = result["by_origin"].copy()
    st.dataframe(table, hide_index=True, column_config={
        c: st.column_config.NumberColumn(format="%.2f") for c in
        ("median", "p25", "p75", "listing_median", "listing_low", "listing_high") if c in table})
    price_chart(table, unit)
    left, right = st.columns(2)
    with left:
        st.markdown("**By supplier** (shipments)")
        if not result["by_supplier"].empty:
            st.dataframe(result["by_supplier"].head(15), hide_index=True, column_config={
                c: st.column_config.NumberColumn(format="%.2f") for c in ("median", "min", "max")})
    with right:
        st.markdown("**Listing prices** (indicative ranges sellers publish)")
        if not result["listings"].empty:
            st.dataframe(result["listings"].head(15), hide_index=True, column_config={
                c: st.column_config.NumberColumn(format="%.2f") for c in ("price_min", "price_max")})
    st.caption("Shipment prices are declared value ÷ quantity after unit normalisation. Listing origin is the origin "
               "stated in the listing, or the seller's country when the listing doesn't say ('origin_from').")


# ------------------------------------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("Sourcing assistant")
    st.write("Buyers describe what they need in plain words. Every supplier, number and sentence shown comes from "
             "the trade knowledge graph and carries the IDs it was read from.")
    try:
        nodes = run("MATCH (n) RETURN count(n) AS n")[0]["n"]
        st.success(f"Graph connected: {nodes:,} nodes")
    except Exception as exc:          # noqa: BLE001 — show any connection problem on screen
        st.error(f"Graph not reachable: {exc}")
        st.stop()
    st.markdown("**Language model:** none. Requests are read by rules on the reference tables and a local "
                "HS-code classifier.  \n**Cost per query:** US$0.00")
    st.markdown("**Guardrails**\n- Only graph facts are shown\n- Each requirement is checked per seller\n"
                "- Nothing found → said plainly, with the closest alternatives and what was relaxed")

search_tab, card_tab, price_tab, rfq_tab = st.tabs(
    ["🔎 Search", "🏢 Supplier scorecard", "💲 Price comparison", "📝 Post a sourcing request"])

# ------------------------------------------------------------------------------------------------ 1. search
with search_tab:
    st.subheader("What are you looking for?")
    example = st.selectbox("Example requests (POC test set)", ["(type your own)"] + EXAMPLES, key="search_example")
    text = st.text_input("Request", value=st.query_params.get("q", "") if example == "(type your own)" else example,
                         placeholder="e.g. brake pads with IATF 16949, no China origin")
    if text:
        result = poc.ask(text)
        request = result["request"]
        item = request["items"][0]
        options = [item["hs6"]] if item.get("hs6") else []
        options += [c for c, _ in item.get("alternatives", []) if c not in options]
        options += [c for c in poc.hs_codes() if c not in options]
        chosen = st.selectbox("HS code (correct it if the classifier got it wrong)", options, format_func=hs_label,
                              key=f"hs_{text}")
        if chosen != item.get("hs6"):
            result = poc.ask(text, hs_override=chosen)
            request = result["request"]
        with st.expander("What the assistant understood", expanded=True):
            understood_table(request)
        found = result["suppliers"]

        def suppliers_block():
            st.markdown("### Suppliers")
            show_notes(found["notes"])
            if found["sellers"]:
                st.caption(f"{found['total_candidates']} platform sellers have shipped or listed HS {found['hs6']}; "
                           f"top {len(found['sellers'])} shown.")
                seller_cards(found["sellers"])

        def prices_block():
            if "prices" in request["intent"]:
                st.markdown("### Prices")
                price_section(result["prices"], found["hs6"] or chosen)

        for block in ((prices_block, suppliers_block) if request["intent"][0] == "prices"
                      else (suppliers_block, prices_block)):
            block()
        footer(result["ms"])

# ------------------------------------------------------------------------------------------------ 2. scorecard
with card_tab:
    st.subheader("Supplier scorecard")
    c1, c2 = st.columns([1, 2])
    with c1:
        preset = st.selectbox("Test-set companies", ["(type your own)", "CMP-04013", "CMP-00260", "CMP-04471"])
    with c2:
        key = st.text_input("Company ID (CMP-…, ENT-…, EXT-…) or part of a name",
                            value=st.query_params.get("company", "") if preset == "(type your own)" else preset)
    if key:
        if not key.upper().startswith(("CMP-", "ENT-", "EXT-")):
            matches = poc.scorecard.find_by_name(key)
            if matches.empty:
                st.info("No company with that name in the graph.")
                key = None
            else:
                pick = st.selectbox("Companies with that name", matches.entity_id,
                                    format_func=lambda e: f"{e} · " + matches.set_index('entity_id').loc[e, 'name'])
                key = pick
        if key:
            out = poc.card(key.strip().upper() if key.upper().startswith(("CMP-", "ENT-")) else key.strip())
            c = out["card"]
            if c is None:
                st.error("That ID is not in the graph.")
            else:
                ident = c["identity"]
                st.markdown(f"## {ident['name']}")
                st.caption(f"{ident['entity_id']} · {ident['country_name']} · registered type: "
                           f"{(ident['type'] or 'off-platform').lower()} · "
                           f"registrations: {', '.join(r['company_id'] for r in ident['registrations']) or 'none (off-platform)'}")
                m = st.columns(5)
                m[0].metric("Export shipments", f"{len(c['exports']):,}")
                m[1].metric("Export value", money(c["export_value"]))
                m[2].metric("Buyers", c["buyers"].shape[0] if not c["buyers"].empty else 0)
                m[3].metric("Import shipments", f"{len(c['imports']):,}")
                m[4].metric("Certifications", len(ident["certifications"]))

                st.markdown("### Risk flags")
                for f in c["flags"]:
                    st.markdown(f"{LEVEL_ICON.get(f['level'], '')} **{f['flag']} · {f['level']}**: {f['finding']}"
                                + (f"  \n<small>Evidence: {f['evidence']}</small>" if f["evidence"] else ""),
                                unsafe_allow_html=True)

                st.markdown("### Registrations (all merged into this company)")
                regs = pd.DataFrame(ident["registrations"])
                st.dataframe(regs[[c for c in ("company_id", "name", "company_type", "city", "registered_on",
                                               "year_established", "employee_range", "website") if c in regs]],
                             hide_index=True)
                st.markdown("**Certifications:** " + (", ".join(ident["certifications"]) or "none on record"))

                if not c["history"].empty:
                    st.markdown("### Trade history (exports by quarter)")
                    hist = c["history"].set_index("quarter")
                    every = pd.period_range(hist.index.min(), hist.index.max(), freq="Q").astype(str)
                    hist = hist.reindex(every, fill_value=0)          # quarters with no exports show as 0, not hidden
                    st.bar_chart(hist[["value_usd"]], y_label="US$", x_label="quarter")
                    a, b = st.columns(2)
                    with a:
                        st.markdown("**Buyers**")
                        st.dataframe(c["buyers"], hide_index=True, column_config={
                            "share_of_value": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                            "value_usd": st.column_config.NumberColumn(format="%.0f")})
                        st.markdown("**Products shipped (HS)**")
                        st.dataframe(c["products_shipped"], hide_index=True, column_config={
                            "share_of_value": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                            "value_usd": st.column_config.NumberColumn(format="%.0f")})
                    with b:
                        st.markdown("**Destinations**")
                        st.dataframe(c["destinations"], hide_index=True, column_config={
                            "share_of_value": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                            "value_usd": st.column_config.NumberColumn(format="%.0f")})
                        st.markdown("**Origins of the goods it ships**")
                        st.dataframe(c["origins"], hide_index=True, column_config={
                            "share_of_value": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                            "value_usd": st.column_config.NumberColumn(format="%.0f")})
                else:
                    st.info("No export shipments on record.")
                if not c["suppliers"].empty:
                    st.markdown("**Who supplies it (imports)**")
                    st.dataframe(c["suppliers"], hide_index=True, column_config={
                        "share_of_value": st.column_config.ProgressColumn(format="percent", min_value=0, max_value=1),
                        "value_usd": st.column_config.NumberColumn(format="%.0f")})

                st.markdown("### Platform responsiveness")
                p = c["platform"]
                r = st.columns(4)
                r[0].metric("Chat requests accepted", f"{p['chats_accepted']} of {p['chat_requests_received']}")
                r[1].metric("RFQs answered", p["rfqs_answered"])
                r[2].metric("Quotations sent", p["quotations_sent"])
                r[3].metric("Profile views received", p["profile_views_received"])
                if p["rfq_examples"]:
                    st.caption("RFQs answered: " + ", ".join(p["rfq_examples"]))
                if not c["listings"].empty:
                    st.markdown("**Product listings**")
                    st.dataframe(c["listings"], hide_index=True)
                footer(out["ms"])

# ------------------------------------------------------------------------------------------------ 3. prices
with price_tab:
    st.subheader("Price comparison")
    st.write("Unit prices from real shipments (by origin and by supplier) next to the prices sellers list.")
    ptext = st.text_input("Product", value="refined white sugar ICUMSA 45",
                          help="Grades and sizes such as '1121', 'ICUMSA 45' or '205/55R16' narrow the comparison.")
    if ptext:
        out = poc.price_check(ptext)
        options = ([out["hs6"]] if out["hs6"] else []) + [c for c in poc.hs_codes() if c != out["hs6"]]
        chosen = st.selectbox("HS code", options, format_func=hs_label, key=f"phs_{ptext}")
        if chosen != out["hs6"]:
            out = poc.price_check(ptext, hs_override=chosen)
        price_section(out["prices"], chosen)
        footer(out["ms"])

# ------------------------------------------------------------------------------------------------ 4. post RFQ
with rfq_tab:
    st.subheader("Post a sourcing request")
    rfq_ids = ["(paste your own)"] + ["RFQ-0007", "RFQ-0027", "RFQ-0052", "RFQ-0257", "RFQ-0399"] + \
              [r for r in poc.rfqs() if r not in ("RFQ-0007", "RFQ-0027", "RFQ-0052", "RFQ-0257", "RFQ-0399")]
    wanted = st.query_params.get("rfq")
    rid = st.selectbox("Load an RFQ from rfqs.json", rfq_ids, index=rfq_ids.index(wanted) if wanted in rfq_ids else 0)
    loaded = poc.rfqs().get(rid)
    text = st.text_area("RFQ text", value=loaded["text"] if loaded else "", height=160)
    buyer = st.text_input("Buyer company ID (optional; the buyer is never suggested to itself)",
                          value=loaded["buyer_company_id"] if loaded else "")
    if text:
        parsed = poc.parse_posted_rfq(text)
        st.markdown("#### Parsed fields: correct anything that is wrong, then search")
        names = poc.countries()
        codes = list(names)
        items = pd.DataFrame([{"product": i["product"], "hs6": i.get("hs6"),
                               "quantity": i.get("quantity_canonical"), "unit": i.get("canonical_unit")}
                              for i in parsed["items"]] or [{"product": "", "hs6": None, "quantity": None, "unit": None}])
        items = st.data_editor(items, num_rows="dynamic", hide_index=True, key=f"items_{rid}_{hash(text)}",
                               column_config={
                                   "hs6": st.column_config.SelectboxColumn("HS code", options=list(poc.hs_codes())),
                                   "quantity": st.column_config.NumberColumn("quantity (canonical)"),
                                   "unit": st.column_config.SelectboxColumn(options=["KG", "PCS", "SQM", "PAIRS", "CT"])})
        a, b, c = st.columns(3)
        dest_iso = parsed["destination_country"]
        with a:
            dest = st.selectbox("Destination country", [None] + codes,
                                index=(codes.index(dest_iso) + 1) if dest_iso in codes else 0,
                                format_func=lambda x: "(none)" if x is None else names[x], key=f"dest_{hash(text)}")
            port = st.text_input("Destination port", value=(parsed["destination"] or {}).get("port") or "",
                                 key=f"port_{hash(text)}")
        with b:
            certs = st.multiselect("Required certifications", poc.certifications(),
                                   default=[x for x in parsed["certifications"] if x in poc.certifications()],
                                   key=f"certs_{hash(text)}")
            incoterm = st.text_input("Incoterm", value=parsed["incoterm"] or "", key=f"inc_{hash(text)}")
        with c:
            preferred = st.multiselect("Preferred origins", codes, default=parsed["preferred_origins"],
                                       format_func=names.get, key=f"pref_{hash(text)}")
            excluded = st.multiselect("Excluded origins", codes, default=parsed["excluded_origins"],
                                      format_func=names.get, key=f"excl_{hash(text)}")
        if parsed["missing"]:
            st.info("Not found in the text: " + ", ".join(parsed["missing"]) + ". Fill it in above if you know it.")
        rfq_date = loaded["created_at"][:10] if loaded else None
        as_of = date.today().isoformat()
        if rfq_date and st.checkbox(f"Use only evidence from before the RFQ date ({rfq_date}), as in the Task 4 evaluation"):
            as_of = rfq_date
        if st.button("Find suppliers", type="primary"):
            corrected = {**parsed,
                         "items": [{"product": r.product, "hs6": r.hs6,
                                    "quantity_canonical": None if pd.isna(r.quantity) else float(r.quantity),
                                    "canonical_unit": r.unit if isinstance(r.unit, str) else None}
                                   for r in items.itertuples() if isinstance(r.product, str) and r.product],
                         "destination_country": dest,
                         "destination": {"port": port or None, "country_iso": dest} if dest else None,
                         "certifications": certs, "incoterm": incoterm or None,
                         "preferred_origins": [x for x in preferred if x not in excluded], "excluded_origins": excluded}
            out = poc.post_rfq(corrected, buyer_company_id=buyer or None, as_of=as_of)
            for res in out["results"]:
                item = res["item"]
                qty = f" · {item['quantity_canonical']:,.0f} {item['canonical_unit']}" if item.get("quantity_canonical") else ""
                st.markdown(f"### {item['product']} · HS {item.get('hs6') or '?'}{qty}")
                show_notes(res["notes"])
                if res["sellers"]:
                    seller_cards(res["sellers"])
            footer(out["ms"])
