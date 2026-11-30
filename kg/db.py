"""Neo4j connection helper. Reads credentials from .env at the repo root."""
import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")


@lru_cache(maxsize=1)
def get_driver():
    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    )
    driver.verify_connectivity()
    return driver


def run(query, **params):
    """Run a query and return a list of dicts."""
    records, _, _ = get_driver().execute_query(query, params, database_=DATABASE)
    return [r.data() for r in records]


if __name__ == "__main__":
    info = run(
        "CALL dbms.components() YIELD name, versions, edition "
        "RETURN name, versions[0] AS version, edition"
    )[0]
    nodes = run("MATCH (n) RETURN count(n) AS nodes")[0]["nodes"]
    print(f"Connected to {os.environ['NEO4J_URI']}: {info['name']} {info['version']} "
          f"({info['edition']}), database '{DATABASE}', {nodes} nodes")
