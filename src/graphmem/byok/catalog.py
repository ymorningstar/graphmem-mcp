"""Provider catalog for the BYOK multi-provider gateway.

Every entry is a plain data record; there are no network calls at import time.
Providers whose public endpoint is not stable ship with an empty ``base_url`` and
must be configured with ``byok keys add <id> --base-url ...``.
"""

from __future__ import annotations

from dataclasses import dataclass

FAMILIES = ("openai", "anthropic", "gemini", "ollama", "pollinations")


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    family: str
    base_url: str = ""
    env: tuple[str, ...] = ()
    free: bool = False
    models: tuple[str, ...] = ()
    note: str = ""

    @property
    def needs_key(self) -> bool:
        return self.family not in ("ollama", "pollinations")


def _p(
    pid: str,
    label: str,
    family: str,
    base: str = "",
    env: tuple[str, ...] = (),
    free: bool = False,
    models: tuple[str, ...] = (),
    note: str = "",
) -> Provider:
    return Provider(pid, label, family, base, env, free, models, note)


PROVIDERS: tuple[Provider, ...] = (
    # Cloud / free-tier gateways
    _p("nvidia-nim", "NVIDIA NIM", "openai", "https://integrate.api.nvidia.com/v1",
       ("NVIDIA_API_KEY",), True, ("meta/llama-3.1-70b-instruct",)),
    _p("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1",
       ("OPENROUTER_API_KEY",), True,
       ("openai/gpt-4o-mini", "anthropic/claude-sonnet-4", "google/gemini-2.0-flash-001")),
    _p("groq", "Groq", "openai", "https://api.groq.com/openai/v1",
       ("GROQ_API_KEY",), True, ("llama-3.3-70b-versatile", "llama-3.1-8b-instant")),
    _p("cerebras", "Cerebras", "openai", "https://api.cerebras.ai/v1",
       ("CEREBRAS_API_KEY",), True, ("llama-3.3-70b",)),
    _p("sambanova", "SambaNova", "openai", "https://api.sambanova.ai/v1",
       ("SAMBANOVA_API_KEY",), True, ("Meta-Llama-3.1-70B-Instruct",)),
    _p("gemini", "Google Gemini (AI Studio)", "gemini",
       "https://generativelanguage.googleapis.com/v1beta",
       ("GEMINI_API_KEY", "GOOGLE_API_KEY"), True,
       ("gemini-2.5-flash", "gemini-2.5-pro")),
    _p("huggingface", "Hugging Face Router", "openai",
       "https://router.huggingface.co/v1", ("HF_TOKEN", "HUGGINGFACE_API_KEY"), True,
       ("meta-llama/Llama-3.3-70B-Instruct",)),
    _p("cloudflare-workers-ai", "Cloudflare Workers AI", "openai",
       "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
       ("CLOUDFLARE_API_TOKEN",), True, ("@cf/meta/llama-3.1-8b-instruct",),
       note="requires CLOUDFLARE_ACCOUNT_ID"),
    _p("github-models", "GitHub Models", "openai",
       "https://models.github.ai/inference", ("GITHUB_TOKEN",), True,
       ("openai/gpt-4o-mini",)),
    _p("pollinations", "Pollinations Free", "pollinations",
       "https://text.pollinations.ai/openai", (), True,
       ("openai", "mistral", "llama")),
    _p("clinepass", "ClinePass", "openai", "", ("CLINEPASS_API_KEY",), True,
       note="set --base-url from your Cline dashboard"),
    _p("kilo", "Kilo.ai", "openai", "", ("KILO_API_KEY",), True,
       note="set --base-url from your Kilo dashboard"),
    _p("opencode-zen", "OpenCode Zen", "openai", "", ("OPENCODE_API_KEY",), True,
       note="set --base-url from your OpenCode dashboard"),
    _p("opencode-go", "OpenCode Go", "openai", "", ("OPENCODE_API_KEY",), True,
       note="set --base-url from your OpenCode dashboard"),
    _p("vercel-ai-gateway", "Vercel AI Gateway", "openai",
       "https://ai-gateway.vercel.sh/v1", ("VERCEL_AI_GATEWAY_API_KEY",), True,
       ("openai/gpt-4o-mini",)),
    # Flagship / enterprise
    _p("anthropic", "Anthropic", "anthropic", "https://api.anthropic.com/v1",
       ("ANTHROPIC_API_KEY",), False,
       ("claude-sonnet-4-5", "claude-haiku-4-5"), note="optional ANTHROPIC_WORKSPACE_ID"),
    _p("openai", "OpenAI API", "openai", "https://api.openai.com/v1",
       ("OPENAI_API_KEY",), False, ("gpt-4o-mini", "gpt-4.1-mini")),
    _p("openai-chatgpt", "OpenAI / ChatGPT", "openai", "https://api.openai.com/v1",
       ("OPENAI_API_KEY",), False, ("gpt-4o-mini",),
       note="ChatGPT OAuth tokens are not supported; use an API key"),
    _p("vertex-ai", "Google Vertex AI", "openai", "", ("GOOGLE_APPLICATION_CREDENTIALS",),
       False, note="ADC/OAuth requires a gateway; set --base-url"),
    _p("bedrock", "Amazon Bedrock", "openai", "", ("AWS_ACCESS_KEY_ID",), False,
       note="SigV4 requires a gateway; set --base-url"),
    _p("azure-openai", "Azure OpenAI", "openai",
       "https://{resource}.openai.azure.com/openai/v1", ("AZURE_OPENAI_API_KEY",),
       False, ("gpt-4o-mini",), note="requires AZURE_OPENAI_RESOURCE"),
    _p("xai", "xAI Grok", "openai", "https://api.x.ai/v1", ("XAI_API_KEY",),
       False, ("grok-3-mini",)),
    _p("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1",
       ("DEEPSEEK_API_KEY",), False, ("deepseek-chat",)),
    _p("mistral", "Mistral", "openai", "https://api.mistral.ai/v1",
       ("MISTRAL_API_KEY",), False, ("mistral-small-latest",)),
    _p("codestral", "Codestral", "openai", "https://codestral.mistral.ai/v1",
       ("CODESTRAL_API_KEY", "MISTRAL_API_KEY"), False, ("codestral-latest",)),
    _p("cohere", "Cohere", "openai", "https://api.cohere.ai/compatibility/v1",
       ("COHERE_API_KEY",), False, ("command-r-plus",)),
    # Global inference / specialized
    _p("together", "Together AI", "openai", "https://api.together.xyz/v1",
       ("TOGETHER_API_KEY",), False, ("meta-llama/Llama-3.3-70B-Instruct-Turbo",)),
    _p("deepinfra", "DeepInfra", "openai", "https://api.deepinfra.com/v1/openai",
       ("DEEPINFRA_API_KEY",), False, ("meta-llama/Meta-Llama-3.1-70B-Instruct",)),
    _p("fireworks", "Fireworks AI", "openai", "https://api.fireworks.ai/inference/v1",
       ("FIREWORKS_API_KEY",), False,
       ("accounts/fireworks/models/llama-v3p1-70b-instruct",)),
    _p("nebius", "Nebius Token Factory", "openai", "https://api.studio.nebius.com/v1",
       ("NEBIUS_API_KEY",), False, ("meta-llama/Llama-3.3-70B-Instruct",)),
    _p("novita", "Novita AI", "openai", "https://api.novita.ai/v3/openai",
       ("NOVITA_API_KEY",), False, ("meta-llama/llama-3.1-70b-instruct",)),
    _p("dashscope", "Alibaba Cloud DashScope", "openai",
       "https://dashscope.aliyuncs.com/compatible-mode/v1", ("DASHSCOPE_API_KEY",),
       False, ("qwen-plus",)),
    _p("qwencloud-token", "QwenCloud Token", "openai",
       "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
       ("QWENCLOUD_API_KEY",), False, ("qwen-plus",)),
    _p("qwencloud-coding", "QwenCloud Coding", "openai",
       "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
       ("QWENCLOUD_API_KEY",), False, ("qwen3-coder-plus",)),
    _p("kimi", "Kimi", "openai", "https://api.moonshot.cn/v1", ("MOONSHOT_API_KEY",),
       False, ("moonshot-v1-8k",)),
    _p("kimi-code", "Kimi Code", "openai", "https://api.moonshot.cn/v1",
       ("MOONSHOT_API_KEY",), False, ("kimi-k2-0905-preview",)),
    _p("minimax", "MiniMax", "openai", "https://api.minimax.chat/v1",
       ("MINIMAX_API_KEY",), False, ("MiniMax-Text-01",)),
    _p("siliconflow", "SiliconFlow", "openai", "https://api.siliconflow.cn/v1",
       ("SILICONFLOW_API_KEY",), False, ("Qwen/Qwen2.5-72B-Instruct",)),
    _p("zai", "Z.ai", "openai", "https://api.z.ai/api/paas/v4", ("ZAI_API_KEY",),
       False, ("glm-4.5",)),
    _p("zai-api", "Z.ai API", "openai", "https://api.z.ai/api/paas/v4",
       ("ZAI_API_KEY",), False, ("glm-4.5-air",)),
    _p("chutes", "Chutes", "openai", "https://llm.chutes.ai/v1", ("CHUTES_API_KEY",),
       True, ("deepseek-ai/DeepSeek-V3",)),
    _p("featherless", "Featherless AI", "openai", "https://api.featherless.ai/v1",
       ("FEATHERLESS_API_KEY",), False,
       ("mistralai/Mistral-Small-24B-Instruct-2501",)),
    _p("scaleway", "Scaleway", "openai", "https://api.scaleway.ai/v1",
       ("SCALEWAY_API_KEY",), False, ("llama-3.3-70b-instruct",)),
    _p("wandb", "W&B Inference", "openai", "https://api.inference.wandb.ai/v1",
       ("WANDB_API_KEY",), False, ("meta-llama/Llama-3.1-8B-Instruct",)),
    _p("lightning", "Lightning AI", "openai", "https://lightning.ai/api/v1",
       ("LIGHTNING_API_KEY",), False, ("meta-llama/Llama-3.3-70B-Instruct",)),
    _p("poolside", "Poolside AI", "openai", "https://api.poolside.ai/v1",
       ("POOLSIDE_API_KEY",), False, ("poolside/laguna-xs.2",)),
    _p("zenmux", "ZenMux", "openai", "", ("ZENMUX_API_KEY",), False,
       note="set --base-url from your ZenMux dashboard"),
    _p("opper", "Opper", "openai", "https://api.opper.ai/v1", ("OPPER_API_KEY",),
       False, note="set --base-url if your tenant uses a custom host"),
    _p("tokenrouter", "TokenRouter", "openai", "", ("TOKENROUTER_API_KEY",),
       False, note="set --base-url from your TokenRouter dashboard"),
    _p("nararoute", "NaraRoute", "openai", "", ("NARAROUTE_API_KEY",), False,
       note="set --base-url from your NaraRoute dashboard"),
    _p("orcarouter", "OrcaRouter", "openai", "", ("ORCAROUTER_API_KEY",),
       False, note="set --base-url from your OrcaRouter dashboard"),
    _p("atlascloud", "Atlas Cloud", "openai", "", ("ATLASCLOUD_API_KEY",), False,
       note="set --base-url from your Atlas Cloud dashboard"),
    _p("wafer", "Wafer", "openai", "", ("WAFER_API_KEY",), False,
       note="set --base-url from your Wafer dashboard"),
    _p("agnes", "Agnes AI", "openai", "", ("AGNES_API_KEY",), False,
       note="set --base-url from your Agnes dashboard"),
    _p("llm7", "LLM7.io", "openai", "https://api.llm7.io/v1", ("LLM7_API_KEY",),
       True, ("gpt-4o-mini", "mistral-small")),
    _p("experiential-labs", "Experiential Labs", "openai", "",
       ("EXPERIENTIAL_API_KEY",), False, note="set --base-url"),
    _p("cheaper-inference", "Cheaper Inference", "openai", "",
       ("CHEAPER_INFERENCE_API_KEY",), False, note="set --base-url"),
    _p("xkiro", "xKiro", "openai", "", ("XKIRO_API_KEY",), False,
       note="set --base-url"),
    _p("ollama-cloud", "Ollama Cloud", "openai", "https://ollama.com/v1",
       ("OLLAMA_API_KEY",), False, ("gpt-oss:120b",)),
    _p("perplexity", "Perplexity", "openai", "https://api.perplexity.ai",
       ("PERPLEXITY_API_KEY",), False, ("sonar",)),
    _p("hyperbolic", "Hyperbolic", "openai", "https://api.hyperbolic.xyz/v1",
       ("HYPERBOLIC_API_KEY",), False, ("meta-llama/Llama-3.3-70B-Instruct",)),
    _p("moonshot", "Moonshot", "openai", "https://api.moonshot.ai/v1",
       ("MOONSHOT_API_KEY",), False, ("moonshot-v1-8k",)),
    _p("baidu-qianfan", "Baidu Qianfan", "openai", "https://qianfan.baidubce.com/v2",
       ("QIANFAN_API_KEY",), False, ("ernie-4.5-turbo-128k",)),
    _p("tencent-hunyuan", "Tencent Hunyuan", "openai",
       "https://api.hunyuan.cloud.tencent.com/v1", ("HUNYUAN_API_KEY",), False,
       ("hunyuan-turbos-latest",)),
    _p("iflytek-spark", "iFlytek Spark", "openai",
       "https://spark-api-open.xf-yun.com/v1", ("SPARK_API_KEY",), False,
       ("generalv3.5",)),
    _p("yi", "01.AI Yi", "openai", "https://api.lingyiwanwu.com/v1", ("YI_API_KEY",),
       False, ("yi-large",)),
    _p("stepfun", "StepFun", "openai", "https://api.stepfun.com/v1",
       ("STEPFUN_API_KEY",), False, ("step-2-16k",)),
    _p("upstage", "Upstage", "openai", "https://api.upstage.ai/v1",
       ("UPSTAGE_API_KEY",), False, ("solar-pro",)),
    _p("github-copilot", "GitHub Copilot", "openai", "https://api.githubcopilot.com",
       ("GITHUB_COPILOT_TOKEN",), False, note="requires a Copilot token exchange"),
    # Local / offline
    _p("ollama", "Ollama (local)", "ollama", "http://127.0.0.1:11434", (), True,
       ("llama3.2", "qwen2.5")),
    _p("lmstudio", "LM Studio", "openai", "http://127.0.0.1:1234/v1", (), True,
       ("local-model",), note="start the LM Studio server first"),
    _p("llamacpp", "LLaMA.cpp server", "openai", "http://127.0.0.1:8080/v1", (),
       True, ("local-model",), note="start llama-server first"),
    # Custom endpoints
    _p("custom-openai", "Custom OpenAI-compatible", "openai", "",
       ("CUSTOM_OPENAI_API_KEY",), False, note="requires --base-url"),
    _p("custom-anthropic", "Custom Anthropic Messages", "anthropic",
       "https://api.anthropic.com/v1", ("CUSTOM_ANTHROPIC_API_KEY",), False,
       note="override --base-url for proxies"),
)

PROVIDER_INDEX: dict[str, Provider] = {p.id: p for p in PROVIDERS}


def get_provider(provider_id: str) -> Provider:
    try:
        return PROVIDER_INDEX[provider_id]
    except KeyError:
        raise KeyError(f"unknown provider {provider_id!r}") from None


def catalog_size() -> int:
    return len(PROVIDERS)
