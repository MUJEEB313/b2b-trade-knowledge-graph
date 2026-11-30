// 3d. The $k companies most similar to company X by trade pattern (cosine over feature shares)
MATCH (:Registration {company_id: $company_id})-[:REGISTRATION_OF]->(x:Company)
// candidates: companies sharing at least one HS code with X in the same role
CALL (x) {
  MATCH (x)-[:EXPORTS_HS]->(:HSCode)<-[:EXPORTS_HS]-(c:Company) RETURN c
  UNION
  MATCH (x)-[:IMPORTS_HS]->(:HSCode)<-[:IMPORTS_HS]-(c:Company) RETURN c
}
WITH x, collect(c) + [x] AS companies
UNWIND companies AS co
// the trade-pattern features of each company, as raw counts per group
CALL (co) {
  MATCH (co)-[e:EXPORTS_HS]->(h:HSCode)
  RETURN 'export_hs' AS grp, 'exports HS ' + h.code AS feature, toFloat(e.shipments) AS n
  UNION ALL
  MATCH (co)-[i:IMPORTS_HS]->(h:HSCode)
  RETURN 'import_hs' AS grp, 'imports HS ' + h.code AS feature, toFloat(i.shipments) AS n
  UNION ALL
  MATCH (co)-[:SHIPPED]->(:Shipment)-[:DESTINATION]->(d:Country)
  RETURN 'export_market' AS grp, 'ships to ' + d.iso2 AS feature, toFloat(count(*)) AS n
  UNION ALL
  MATCH (co)<-[:CONSIGNED_TO]-(:Shipment)-[:ORIGIN]->(o:Country)
  RETURN 'import_origin' AS grp, 'buys from ' + o.iso2 AS feature, toFloat(count(*)) AS n
}
// counts -> shares within each group, then one vector (list of {f, w}) per company
WITH x, co, grp, collect({f: feature, n: n}) AS items, sum(n) AS total
UNWIND items AS it
WITH x, co, collect({f: it.f, w: it.n / total}) AS vec
WITH x, collect({co: co, vec: vec}) AS all
WITH x, all, [v IN all WHERE v.co = x][0].vec AS xv
UNWIND all AS cand
WITH x, xv, cand.co AS c, cand.vec AS cv
WHERE c <> x
// cosine similarity = dot(xv, cv) / (|xv| * |cv|)
WITH x, xv, c, cv,
     [a IN xv WHERE any(b IN cv WHERE b.f = a.f) |
       {f: a.f, contrib: a.w * [b IN cv WHERE b.f = a.f][0].w}] AS shared
WITH x, c, shared,
     reduce(s = 0.0, p IN shared | s + p.contrib) /
     (sqrt(reduce(s = 0.0, a IN xv | s + a.w * a.w)) * sqrt(reduce(s = 0.0, b IN cv | s + b.w * b.w))) AS similarity
ORDER BY similarity DESC, c.entity_id
LIMIT $k
// the three shared features that contribute most: the explanation
CALL (shared) {
  UNWIND shared AS p
  WITH p ORDER BY p.contrib DESC LIMIT 3
  RETURN collect(p.f) AS top_shared_features
}
RETURN c.entity_id AS entity_id, c.name AS company, c.country_iso AS country, c.on_platform AS on_platform,
       c.type_class AS type, round(similarity, 3) AS similarity, size(shared) AS shared_features, top_shared_features
