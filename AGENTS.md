# AGENTS.md

- Include Beszel Hub and system context in logs.
- Preserve cached system data during partial API failures.
- Return unavailable data as `None`; do not convert missing measurements to zero.
- Keep config entry schema and entity unique IDs stable unless a migration is included.
