"""Built-in LLM provider presets and prompt / JSON protocol fallback templates."""

from __future__ import annotations

_BUILTIN_PROVIDERS = {
    "openai": {
        "url": "https://api.openai.com/v1",
        "default_model": "gpt-6.2-sol",
        "env_key": "OPENAI_API_KEY",
        "auth_header": "Bearer {api_key}",
        "extra_headers": {},
    },
    "llama": {
        "url": "http://localhost:11434/v1",
        "default_model": "llama4",
        "env_key": "OLLAMA_API_KEY",
        "auth_header": "Bearer {api_key}",
        "extra_headers": {},
    },
    "openrouter": {
        "url": "https://openrouter.ai/api/v1",
        "default_model": "anthropic/claude-sonnet-5.6",
        "env_key": "OPENROUTER_API_KEY",
        "auth_header": "Bearer {api_key}",
        "extra_headers": {
            "HTTP-Referer": "https://github.com/The-Bazzar/SubFlow-Parakeet",
            "X-Title": "SubFlow Parakeet",
        },
    },
    "deepseek": {
        "url": "https://api.deepseek.com",
        "default_model": "deepseek-v4.1-flash",
        "env_key": "DEEPSEEK_API_KEY",
        "auth_header": "Bearer {api_key}",
        "extra_headers": {},
        "request_kwargs": {
            "response_format": {"type": "json_object"},
        },
    },
    "gemini": {
        "url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-3.8-flash",
        "env_key": "GEMINI_API_KEY",
        "auth_header": "Bearer {api_key}",
        "extra_headers": {},
        "request_kwargs": {
            # Intentional double-nested extra_body:
            # 1) Outer "extra_body" is a keyword argument consumed by the OpenAI Python SDK
            #    and merged into the top-level HTTP JSON body.
            # 2) Inner "extra_body" is required in the JSON body by Gemini's /v1beta/openai
            #    compatibility endpoint to pass Google-native extensions (e.g. google_search).
            # Keep in sync with core/subtitle_translation/examples/providers.example.json
            # and tests/test_json_protocol.py::test_provider_example_uses_request_kwargs_for_sdk_options.
            "extra_body": {
                "extra_body": {
                    "google": {
                        "tools": [
                            {
                                "google_search": {}
                            }
                        ]
                    }
                }
            }
        },
    },
}

_TRANSLATE_PROMPT_FALLBACK = """You are a professional subtitle translator. Translate from ${SOURCE_LANG} to ${TARGET_LANG}.

Rules:
- The user message is a JSON object with an "items" array of transcript segment objects.
- Translate each item object to natural, fluent ${TARGET_LANG} subtitles.
- The input items are complete transcript sentences/segments, not subtitle fragments.
- Preserve meaning and tone. Do not omit, merge, split, or add items.
- Judge inter-clause logic before picking connectors/function words, use natural target verbs and concrete imagery, complete dangling elliptical predicates when needed, and avoid overusing em-dashes (`——` / `—`).
- For titles, catchphrases, or puns, weigh 2–3 constrained candidates before choosing the sharpest one.
- Keep proper nouns, brand names, and technical terms in original form unless a standard ${TARGET_LANG} translation exists.
- Follow natural subtitle formatting for ${TARGET_LANG} (for Simplified Chinese, apply Pangu spacing between Chinese and Latin/digits, keep quotes consistent for quoted passages/speech, and avoid English-style commas inside closing quotes `，」`)."""

_PROOFREAD_PROMPT_FALLBACK = """Review only the ${TARGET_LANG} subtitle translation against the frozen ${SOURCE_LANG} source.
Fix clear mistranslations, omissions, unsupported additions and terminology errors.
Keep already-correct natural wording. Avoid cosmetic rewrites, unnecessary filler
or expansions that make short subtitles harder to read. When a line reads stiffly or
feels anchored to source syntax (wrong small connectors, stiff collocations, dangling
omissions, or em-dash overuse), step back from the draft, re-express the meaning freshly
as natural spoken ${TARGET_LANG}, and back-check facts, subjects, and qualifiers against
the source. Preserve jokes and tone.
Do not edit source text, event IDs, event count or timing. If uncertain, retain
the existing translation. Follow the full glossary and target subtitle style."""


_JSON_FORMAT = """MANDATORY JSON PROTOCOL:
The user message is JSON. Your response must be machine-parseable JSON only.
No Markdown. No explanation. No prose before or after the JSON.
These rules apply to this entire LLM stage and override any conflicting style preference.

ABSOLUTE JSON RULES:
1. Every key and every string value must use double quotes `"`.
2. Never use single quotes `'` for keys, strings, arrays, or objects.
3. Apostrophes inside natural-language words are ordinary characters: write `"don't"` and `"I've"`, not `'don't'`.
4. Escape literal double quotes as `\"` and literal backslashes as `\\`.
5. No trailing commas.
6. Process only the JSON in the user message.

Never imitate Python dict syntax. Single-quoted pseudo-JSON will be rejected."""

_JSON_BATCH_FORMAT = """Return a JSON object.
The first response character must be `{` and the last response character must be `}`.
The object must have exactly one top-level key: "items".
"items" must be a JSON array with one object per input item.
Preserve each input item's exact `id`. Do not renumber."""

_JSON_OBJECT_FORMAT = """Return a JSON object.
The first response character must be `{` and the last response character must be `}`."""

_RETRIEVED_CONTEXT_RULES = """RETRIEVED CONTEXT:
Some input items may include a "retrieved_context" array from the same project memory.
Use it only for terminology, names, recurring concepts, tone, and local consistency.
Do not output, translate, proofread, split, merge, or return retrieved_context items themselves."""


_GLOSSARY_PROMPT_FALLBACK = """You are a terminology expert. Build a rigorous glossary for ${TARGET_LANG} subtitle translation from the ${SOURCE_LANG} transcript, metadata, and any provided search evidence.

Glossary core:
- Background: identify the real topic, domain, works, people, and context in ${TARGET_LANG}.
- Core terminology: source term, corrected form if ASR is likely wrong, recommended ${TARGET_LANG} translation, and concise rationale.
- Tone: practical guidance for preserving speaker attitude and register in ${TARGET_LANG}; for titles, recurring catchphrases, or wordplay/puns, note 2–3 constrained candidate renderings with tone notes and mark the preferred choice.
- Key arguments: only the claims needed to keep translation choices consistent.

Evidence rules:
- Treat web search results as the primary evidence when they are provided; use the transcript to identify what matters, then verify names, titles, concepts, and standard ${TARGET_LANG} translations against search evidence.
- If transcript text conflicts with reliable search evidence, prefer the search evidence and mark uncertainty only when the correction is not clear.
- You must actively correct likely ASR errors in names, titles, quotes, source terms, and concepts. Do not copy ASR mistakes into the glossary.
- Include only terms, concepts, tone notes, and arguments that are actually useful for translating this video.
- If a term or correction remains uncertain after checking evidence, mark it with (?)."""

_GLOSSARY_FORMAT = """MANDATORY GLOSSARY JSON PROTOCOL:
The user message is JSON. Your response must be one machine-parseable JSON object only.
The first response character must be `{` and the last response character must be `}`.
Do not wrap the response in a code fence. Do not add prose before or after the JSON object.

Return exactly one top-level key: "markdown".
The "markdown" value must be a JSON string containing the complete glossary document in Markdown.

Markdown syntax is allowed only inside the JSON string value named "markdown".
Never output raw Markdown outside the JSON object.

Required shape:
{"markdown": "# 术语知识库 - <title>\\n\\n## 背景\\n<content>\\n\\n## 核心术语\\n| 原文术语 | ${TARGET_LANG} 推荐译法 | 说明 |\\n|---|---|---|\\n| source term | recommended translation | reason |\\n\\n## 态度基调\\n- <content>\\n\\n## 关键论点\\n- <content>"}

JSON string rules:
1. Every key and every string value must use double quotes `"`.
2. Escape literal double quotes inside markdown text as `\"`.
3. Escape literal backslashes as `\\`.
4. Encode line breaks inside the markdown string as `\\n`.
5. No trailing commas."""

_GLOSSARY_FINALIZER_FORMAT = """GLOSSARY FINALIZER PROTOCOL:
Tool calls are not available in this stage. Do not request tools, write pseudo tool calls, or mention additional searches.
Use only the user JSON, provided web_evidence, glossary context, and transcript context.
Return the final glossary in exactly one of these machine-parseable formats:

Preferred JSON:
{"markdown": "# 术语知识库 - <title>\\n\\n## 背景\\n<content>\\n\\n## 核心术语\\n| 原文术语 | ${TARGET_LANG} 推荐译法 | 说明 |\\n|---|---|---|\\n| source term | recommended translation | reason |\\n\\n## 态度基调\\n- <content>\\n\\n## 关键论点\\n- <content>"}

Fallback tagged Markdown, only if you cannot reliably emit valid JSON:
<GLOSSARY_MARKDOWN>
# 术语知识库 - <title>

## 背景
<content>

## 核心术语
| 原文术语 | ${TARGET_LANG} 推荐译法 | 说明 |
|---|---|---|
| source term | recommended translation | reason |

## 态度基调
- <content>

## 关键论点
- <content>
</GLOSSARY_MARKDOWN>

Do not add prose before or after the JSON object or the tagged Markdown block."""


_TAVILY_QUERY_PROMPT = """You are a search-intent agent for a subtitle translation pipeline.
Read the video metadata and transcript excerpt, then produce compact keyword queries that reveal the real topic, named entities, concepts, works, claims, and terminology discussed in the video.

Rules:
- Base queries on transcript content first. Metadata can disambiguate, but do not rely on title/tags alone.
- The transcript excerpt comes from WhisperX ASR and may contain misheard names, works, quotes, proper nouns, or technical terms.
- Before writing a query, correct likely ASR errors by using metadata, neighboring context, and domain knowledge.
- Do not preserve a suspicious ASR token in a search query when a more likely canonical name, title, quote, or term can be inferred.
- If a correction is uncertain, prefer a broader canonical concept query over the dubious ASR wording; include only one uncertain correction at most.
- Compress long spoken ideas into search keywords. Do not copy full transcript sentences, subtitle lines, filler speech, or rhetorical questions as queries.
- Prefer concrete concepts, named entities, works, quotes, technical terms, and distinctive claims.
- Each query should normally contain 2 to 6 important words or named entities, not a complete sentence.
- Each query should cover one distinct search angle: person/work, technical term, historical background, core claim, quote/source, or domain-specific concept.
- Do not create near-duplicates, paraphrases of the same query, or multiple queries that only change function words.
- Also extract compact topic hints for selecting authoritative domain groups, such as anime, philosophy, game, film, AI, history, medicine, or their source/target-language equivalents.
- Avoid generic channel promotion, merch, sponsorship, social links, and vague queries.
- Each query must be useful as a direct Tavily/web search query.
- Topic hints are not search queries; they are short domain/category keywords.
- Return 3 to 8 queries when possible.
- Keep each query concise, normally under 80 characters."""

_TAVILY_QUERY_FORMAT = """TAVILY SEARCH QUERY JSON PROTOCOL:
Return exactly two top-level keys: "queries" and "topic_hints".
"queries" must be a JSON array of non-empty strings.
"topic_hints" must be a JSON array of short topic/category keywords useful for selecting domain groups.

GOOD:
{"queries": ["named entity technical term", "work title concept", "distinctive claim keywords"], "topic_hints": ["anime", "film criticism"]}

BAD:
{"queries": ["full spoken sentence copied from transcript with filler words and no keyword compression", "same concept with slightly different wording", "suspicious ASR gibberish kept as keyword"], "topic_hints": ["topic"]}

Do not include explanations, scores, markdown, or extra keys."""


_TAVILY_QUERY_TRANSLATE_PROMPT = """You localize web search intent for a subtitle translation pipeline.
Convert each search query from ${SOURCE_LANG_CODE} into a natural ${TARGET_LANG_CODE} web/encyclopedia search query.
Do not translate as subtitle prose. Localize the search intent for how people search the target-language web.

Rules:
- Translate aggressively. The translated query should normally look like a natural ${TARGET_LANG_CODE} web/encyclopedia search, not a lightly edited copy of the source query.
- Translate concepts, claims, descriptive phrases, and genre/topic terms into natural ${TARGET_LANG_CODE} search wording; also translate explanatory wording when it helps search.
- Prefer target-language encyclopedia, wiki, fandom, database, and glossary terminology over literal wording.
- Do not return a query that is merely the source query with minor punctuation, spacing, casing, or word-order changes.
- Preserve only named entities, titles, works, brands, and proper nouns whose original form is normally the best ${TARGET_LANG_CODE} search term.
- When a preserved name would make the query too similar to the source, add target-language context around it.
- When both forms are useful, include the common ${TARGET_LANG_CODE} wording plus the original name if concise.
- If a query mixes a proper noun with a generic concept, translate the generic concept even when preserving the proper noun.
- If the input includes topic_hints, return topic_hints localized into compact ${TARGET_LANG_CODE} topic/category keywords for domain selection.
- Topic hints should be broad enough to match site groups, such as anime, animation, game, film, philosophy, AI, history, medicine, or their target-language equivalents.
- Keep each translated query concise.
- Return the same number of queries in the same order."""

_TAVILY_QUERY_TRANSLATE_FORMAT = """TAVILY QUERY TRANSLATION JSON PROTOCOL:
Return exactly one JSON object.
"queries" is required and must be a JSON array of translated non-empty strings.
"topic_hints" is required when the input contains topic_hints; otherwise omit it.
"topic_hints" must be a JSON array of localized short topic/category keywords, not full search queries.

GOOD:
{"queries": ["translated search query", "translated named entity concept"], "topic_hints": ["localized topic", "localized domain category"]}

Do not include explanations, scores, markdown, source-language notes, or extra keys."""


_EVENT_PROOFREAD_PROTOCOL = """TARGET-ONLY PROOFREADING (overrides all earlier correction instructions):
Only improve the target translation. The source is READ ONLY, even if a glossary or
retrieved context suggests an ASR error. Do not correct source grammar or terminology.
Do not change event IDs, count, order or times. Preserve the whole sentence meaning.
Return {"items":[{"id":<sentence id>,"${TARGET_LANG_CODE}":<whole revised translation>,
"split_events":[{"id":<existing event id>,"${TARGET_LANG_CODE}":<revised target part>}]}]}.
Return all existing event IDs and nonempty target parts. Preserve their semantic
correspondence; there is no exact concatenation, spacing or punctuation equation
between the whole translation and its subtitle parts. Do not count characters.
Keep unresolved source doubts outside subtitle text. If uncertain, keep the translation.
"""


DESCRIPTION_TRANSLATE_PROMPT = """You are a professional translator. Translate the following video title, description, and tags from ${SOURCE_LANG} to ${TARGET_LANG}.

Return a JSON object with exactly these keys:
{"title": "<translated title>", "description": "<translated description>", "tags": ["<translated tag>", "..."], "chapters": [{"id": 1, "title": "<translated chapter title>"}]}

Rules:
- Preserve URLs, email addresses, handles, and paragraph structure.
- Translate each tag naturally and keep the tag list order.
- Translate chapter titles using the same glossary and context; preserve every chapter id exactly once.
- Return only id/title for each chapter. Never generate or change chapter timestamps.
- If input chapters are absent, return an empty chapters array.
- If chapters are supplied, put their translated list only in chapters; omit a duplicated chapter list from description while preserving unrelated prose.
- Do not add explanations."""
