// 3b. Buyers that import category A but never interacted with any seller on the platform
MATCH (:Category {name: $category})<-[:IN_CATEGORY]-(h:HSCode)<-[i:IMPORTS_HS]-(buyer:Company)
WITH buyer, h, i ORDER BY h.code
WITH buyer, sum(i.shipments) AS shipments, sum(i.value_usd) AS value_usd,
     collect(h.code) AS hs_codes, max(i.last) AS last_import
WHERE NOT EXISTS {
  MATCH (buyer)-[:INTERACTED]-(seller:Company)
  WHERE seller.on_platform
    AND (seller.type_class IN $seller_types OR EXISTS { (seller)-[:LISTS]->(:Product) })
}
RETURN buyer.entity_id AS buyer_id, buyer.name AS buyer, buyer.country_iso AS country,
       buyer.on_platform AS on_platform, shipments, toInteger(round(value_usd)) AS value_usd,
       hs_codes, toString(last_import) AS last_import
ORDER BY value_usd DESC
