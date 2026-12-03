# Thin LLMClient interface instead of LangChain

Evolver needs very little from an LLM: send a prompt, get text back, record tokens and cost, and route each request to one of several models. We define our own small `LLMClient` interface with an Anthropic adapter rather than building on LangChain, and we do not use LangGraph for the controller, because the evolution loop is an async producer/consumer pipeline, not a graph of agent steps. Other providers, or a LangChain-backed adapter, can be added later behind the same interface.
