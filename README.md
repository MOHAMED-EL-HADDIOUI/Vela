# ⛵ Vela v2.0

> **Navigate your knowledge with Precision and Style.**

Vela is a production-grade, open-source RAG (Retrieval-Augmented Generation) platform. It transforms monolithic document silos and websites into high-performance, hybrid-search knowledge bases powered by **Vespa**. 

Vela v2.0 introduces the **Luminous Obsidian** design system—a premium, multi-platform interface optimized for web, desktop, and mobile.

---

## ✨ Key Features

*   **🎨 Vela 2.0 Design System**: A stunning, glassmorphism-based UI featuring an ultra-modern dark mode, smooth animations, and a premium "Deep Space" aesthetic.
*   **📱 Multi-Platform Excellence**: 
    *   **PWA Ready**: Installable on Desktop and Mobile.
    *   **Mobile-First UX**: Native-feel swipe gestures and context-aware input handling.
*   **📊 Intelligence Dashboard**: Real-time evaluation of retrieval quality (Precision@K) and answer faithfulness using LLM-as-a-judge.
*   **⚡ Production-Hardened Engine**:
    *   **Modular Architecture**: Domain-driven design for high scalability.
    *   **Graceful Degradation**: Robust handling of Vespa timeouts and LLM rate limits.
    *   **Semantic Caching**: Ultra-fast response times for recurring questions.
*   **🏗️ Flexible Data Modes**:
    *   **Web Mode**: Incremental crawler with robots.txt respect and state management.
    *   **Docs Mode**: Recursive processing of PDFs, Docs, Markdown, and more.

---

## 🚀 Quick Start

### 1. Installation

```bash
pip install vela
```

### 2. Crawl and Process

Define a config (e.g., `configs/my_docs.yml`) and run:

```bash
# Process documents and feed to local Vespa
export VELA_LOCAL=1
vela --config configs/my_docs.yml
```

### 3. Launch the Chat OS

Launch the premium interface with your LLM of choice:

```bash
export OPENROUTER_API_KEY=your_key
export VELA_CONFIG=configs/my_docs.yml

uvicorn vela.api:app --host 0.0.0.0 --port 9000
```
Open **`http://localhost:9000`** to experience Vela 2.0.

---

## 📈 Evaluation & Performance

Vela includes a built-in evaluation framework to ensure your RAG pipeline is accurate.

### Run Evaluator
```bash
vela eval --config configs/eval.yaml --api-url http://localhost:9000
```

### Intelligence Dashboard
Access the dashboard at `/dashboard` to view:
*   **Precision@K Trends**: How well Vespa is retrieving relevant chunks.
*   **Answer Faithfulness**: Scoring how accurately the AI uses the provided context.
*   **Latency P95/P50**: Real-time monitoring of response speeds.

---

## 🛠️ Architecture

Vela is built for the modern AI stack:
*   **Orchestration**: FastAPI (Asynchronous & Modular)
*   **Vector Database**: Vespa (Big Data Serving Engine)
*   **LLM Provider**: OpenRouter (Unified API for GPT-4, Claude, Gemini)
*   **Embeddings**: SentenceTransformers (Local Execution)
*   **Frontend**: Vanilla JS + CSS (Luminous Obsidian Design System)

---

## 🔐 Multi-Tenant Security

Vela is built for enterprise use cases:
*   **JWT Authentication**: Secure every endpoint with industry-standard tokens.
*   **Tenant Isolation**: Automatic YQL filtering ensures users only search data they have permission to access.
*   **Namespace Doc IDs**: Global document IDs are automatically namespaced by tenant ID.

---

## 🤝 Contributing

We welcome contributions! Please see our [Development Guide](CONTRIBUTING.md) for architecture details and setup instructions.

---

**[Vela](https://github.com/MOHAMED-EL-HADDIOUI/Vela)** &middot; Navigate your knowledge.
