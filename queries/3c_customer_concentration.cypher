// 3c. Sellers that send more than $threshold of their export value to a single buyer
MATCH (seller:Company)-[:SHIPPED]->(s:Shipment)
WITH seller, count(s) AS shipments, sum(coalesce(s.value_usd, 0)) AS total_value,
     count(s.value_usd) AS shipments_with_value
WHERE shipments >= $min_shipments AND total_value > 0
MATCH (seller)-[r:SUPPLIES]->(buyer:Company)
WITH seller, shipments, total_value, shipments_with_value, buyer, r
ORDER BY r.value_usd DESC
WITH seller, shipments, total_value, shipments_with_value, count(buyer) AS buyers,
     collect({buyer: buyer, value: r.value_usd, shipments: r.shipments})[0] AS top
WITH seller, shipments, total_value, shipments_with_value, buyers, top, top.value / total_value AS share
WHERE share > $threshold
RETURN seller.entity_id AS seller_id, seller.name AS seller, seller.country_iso AS country,
       seller.on_platform AS on_platform, seller.type_class AS type,
       round(share * 100, 1) AS top_buyer_share_pct,
       top.buyer.name AS top_buyer, top.buyer.country_iso AS top_buyer_country,
       top.shipments AS top_buyer_shipments, toInteger(round(top.value)) AS top_buyer_value_usd,
       toInteger(round(total_value)) AS total_export_value_usd, shipments, buyers, shipments_with_value
ORDER BY share DESC, total_value DESC
