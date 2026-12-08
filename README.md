# Hardware_Checker

Multi-Agent Knowledge Graph & Chatbot for Hardware Requirements Conflict Detection.

## Core Features
- **Multi-Format Ingestion**: Parses `.pdf` (`pdfplumber` / `pypdf`), `.docx` (`python-docx`), `.txt`, and `.xml` (including PURE dataset specs) into a Neo4j knowledge graph.
- **Visual Conflict Graph (Red Highlights)**: Interactive PyVis network view where `[:CONFLICTS_WITH]` relationships and conflicting `(:Requirement)` nodes are highlighted in **RED**.
- **Interactive Chatbot (Query + Update)**:
  - **Query Mode**: Inspects current state, impacted subsystems, and multi-hop conflict chains (e.g., *"What is the current state and can we ship 5G streaming under EUR 180?"*).
  - **Add Mode**: Inserts new `(:Requirement)` nodes via `MERGE`, checks neighbors for conflicts, and updates the live graph (e.g., *"Add requirement: Device must operate in IP69K washdown environments."*).

## Neo4j Schema (4 Nodes, 5 Relationships)
- **Nodes**:
  - `(:Stakeholder {name, role})`
  - `(:Subsystem {name, domain})`
  - `(:Requirement {id, statement, metric, status})`
  - `(:Source {title, type, date})`
- **Relationships**:
  - `(:Stakeholder)-[:BELONGS_TO]->(:Subsystem)`
  - `(:Subsystem)-[:CONSTRAINS]->(:Subsystem)`
  - `(:Stakeholder)-[:REQUESTED]->(:Requirement)`
  - `(:Requirement)-[:EXTRACTED_FROM]->(:Source)`
  - `(:Requirement)-[:CONFLICTS_WITH]->(:Requirement)`

## Quick Start
1. Copy `.env.example` to `.env` and configure `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` (and optionally `OPENAI_API_KEY` or `GOOGLE_API_KEY`).
   - If Neo4j (`bolt://localhost:7687`) is offline, the app automatically runs in **In-Memory Fallback Mode**.
   - If no LLM key is set, the app uses the built-in deterministic graph-traversal agent.
2. Run the Streamlit app:
   ```powershell
   .venv\Scripts\streamlit.exe run app.py
   ```
3. Click **Load Spec_v1 + 6 Change Requests** in the sidebar to populate the baseline spec and 6 change-request files.

## Run Tests
```powershell
.venv\Scripts\pytest.exe -v
```
