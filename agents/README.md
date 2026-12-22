# 01 · Agent Orchestration System

**Problem.** A research assistant may mix unrelated sources, forget earlier decisions or release a draft prematurely. This project makes each handoff inspectable and requires a human decision before file export.

```mermaid
flowchart TD
    A[Task] --> B[Supervisor and recall]
    B --> C[Research next topic]
    C -->|More topics| C
    C -->|Done| D[Writer]
    D --> E[Reviewer]
    E -->|No usable evidence| F[Return unsupported]
    E -->|Quotes checked| G[Pause for decision]
    G -->|Approve| H[Enable text download]
    G -->|Reject| I[Keep draft only]
```

## Walk through the code

1. In [research.py](research.py), a comparison such as `Compare statistics.mean and statistics.median` splits into two topics. The supervisor caps the plan at three topics. Other questions produce a single topic.
2. [workflow.py](workflow.py) looks up up to two related, previously approved briefs using word overlap across the latest 100 approved tasks. The researcher searches the local collection or explicitly selected Wikipedia snippets. Network search has two attempts and an eight-second HTTP timeout per attempt.
3. The writer assembles sourced quotes and links. Optional live mode adds a model summary. The reviewer checks that each supporting quote remains present. The source and relevance of model summaries still require human review.
4. LangGraph saves progress with SqliteSaver and calls `interrupt()`. The same thread ID resumes with `Command(resume=...)`. The API rejects early downloads and duplicate decisions. A rejected draft stays in the history. A job with no usable evidence cannot be approved.
5. A single worker runs jobs outside the web request. The browser polls the stored steps. The graph recursion limit is 12. Step times exclude the human wait. A network task interrupted by a restart can require a fresh submission.

## Demo and experiments

Run `Compare abstract deadline and final report deadline`. Stop the app while the status is **waiting**. Restart, choose the run under Recent work and approve. The download is a text file. Links beginning with `/sources/` are local to the app. Repeating a related task will show the earlier approved brief. Try **Reject** on the second one.

Run `python -m agents.evaluate` to check [20 tasks](tasks.json). Automated decisions in this isolated test do not apply to the real UI. Add a three-part comparison, compare its step count with a simple question, then test a query for which the college has no document.

**What broke during development.** Ordinary full-word matches can confuse related function names. The shared search code gives extra weight to exact dotted identifiers. In research mode, opening each source before approval is still important.

**Next improvement.** Track a revision reason and route rejected work back to the writer with a strict revision cap. For multi-user hosting, add user isolation, a durable job queue and an authenticated approval audit trail.

References include [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) and [MediaWiki search](https://www.mediawiki.org/wiki/API:Search). When sharing online search excerpts, keep the original link and Wikipedia contributor attribution. Review the [CC BY-SA 4.0 terms](https://creativecommons.org/licenses/by-sa/4.0/).
