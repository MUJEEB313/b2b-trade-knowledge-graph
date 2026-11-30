// 3a. For buyer X, alternative suppliers of HS code Y, excluding goods of origin Z
MATCH (:Registration {company_id: $buyer_id})-[:REGISTRATION_OF]->(buyer:Company)
MATCH (hs:HSCode {code: $hs_code})
// suppliers X already buys HS Y from: not "alternatives"
CALL (buyer, hs) {
  OPTIONAL MATCH (current:Company)-[:SHIPPED]->(s:Shipment)-[:CONSIGNED_TO]->(buyer)
  WHERE (s)-[:OF_HS]->(hs)
  RETURN collect(DISTINCT current) AS current_suppliers
}
// every shipment of HS Y by another company, with the origin of the goods
MATCH (seller:Company)-[:SHIPPED]->(s:Shipment)-[:OF_HS]->(hs),
      (s)-[:ORIGIN]->(origin:Country)
WHERE seller <> buyer AND NOT seller IN current_suppliers
OPTIONAL MATCH (s)-[:DESTINATION]->(dest:Country)
WITH buyer, seller,
     [x IN collect({s: s, origin: origin.iso2, dest: dest.iso2}) WHERE x.origin <> $exclude_origin] AS ok,
     count(CASE WHEN origin.iso2 = $exclude_origin THEN 1 END) AS excluded_shipments
WHERE size(ok) > 0
RETURN seller.entity_id AS seller_id, seller.name AS seller, seller.country_iso AS seller_country,
       seller.on_platform AS on_platform,
       size(ok) AS shipments,
       toInteger(round(reduce(v = 0.0, x IN ok | v + coalesce(x.s.value_usd, 0)))) AS value_usd,
       size([x IN ok WHERE x.dest = buyer.country_iso]) AS to_buyer_country,
       reduce(o = [], x IN ok | CASE WHEN x.origin IN o THEN o ELSE o + x.origin END) AS origins,
       toString(reduce(d = date('1900-01-01'), x IN ok | CASE WHEN x.s.date > d THEN x.s.date ELSE d END)) AS last_shipment,
       excluded_shipments AS also_ships_excluded_origin
ORDER BY to_buyer_country > 0 DESC, shipments DESC, value_usd DESC
LIMIT $limit
