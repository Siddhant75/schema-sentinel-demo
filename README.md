# Schema Sentinel Demo

This public repository is a disposable Northstar Commerce target for the
[Schema Sentinel](https://github.com/Siddhant75/schema-sentinel) judge evidence
loop. It contains no production data or credentials.

The **Controlled evidence loop** workflow starts a temporary DataHub OSS stack,
seeds the synthetic catalog, retrieves governance evidence through DataHub's
official stdio MCP server, and runs the immutable Schema Sentinel image. After
the workflow acknowledges the exact safety-case hash, Schema Sentinel commits
the generated dbt migration and opens a real draft pull request in this
repository. It then proves that the risk decision, case hash, PR URL, and commit
SHA were written back to DataHub without replacing the seeded metadata.

After that draft PR is reviewed and merged, the **Post-merge watch** workflow
replays the committed case with DuckDB/dbt and uploads an append-only
verification receipt. Because the temporary DataHub instance is not reachable
after the first workflow ends, post-merge verification never claims a live
catalog update.

Release image:
`docker.io/sid7899999/schema-sentinel@sha256:9d9a831b58eb646d1a5822e00860a46f4b7c471f18993828f6a84d1c5549575d`
