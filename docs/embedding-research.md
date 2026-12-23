# Embedding 模型查證（D24、ADR-010、ADR-001）

- **查證日期**：2026-11-26（ticket 11，實作前）
- **查證方式**：網路搜尋。雲端環境連不到 ollama.com、huggingface.co、bis.gov、govinfo.gov、arxiv.org，**無法直接打開這些頁面**，以下內容來自搜尋引擎對這些頁面的摘錄；Ollama API 的格式另外用官方 Python client（PyPI 套件 `ollama` 0.6.3）的原始碼核對。每一項都附原始連結，**擁有者請在本機打開連結確認一次**（特別是第 3 節「目前是否仍在清單上」）。
- **結論先講**：主力用 `granite-embedding:278m`（不是 `granite-embedding` 或 `:latest`，那是 30M 的純英文版）。`snowflake-arctic-embed2` 的基底權重源自 BAAI 的 bge-m3-retromae，依 ADR-001 **不納入** ticket 12 的比較；要不要破例由擁有者在 D24／D40 檢查點決定。

## 1. granite-embedding 多語言版（IBM）

| 項目 | 查到的內容 | 可信度 |
|---|---|---|
| Ollama 名稱 | **`granite-embedding:278m`**（多語言）。`granite-embedding:30m`（＝`:latest`）只支援英文。另有 `granite-embedding:278m-fp16` 等變體 | 搜尋摘錄 Ollama library／tags 頁 |
| 對應的原始模型 | `ibm-granite/granite-embedding-278m-multilingual`（Hugging Face），2024-12-18 發布 | 模型卡、Replicate 卡 |
| 維度 | **768** | 模型卡、IBM 產品指南、Docker Hub 頁一致 |
| 最長輸入 | **512 token**（超過會被截斷） | 模型卡、Ollama tags 頁 |
| 大小 | 約 563 MB（Ollama 278m tag） | Ollama tags 頁 |
| 架構 | XLM-RoBERTa 類的 encoder（詞彙表涵蓋約 100 種語言） | Granite Embedding 論文 |
| 授權 | **Apache 2.0**（可商用） | 模型卡 metadata、IBM 產品指南 |
| 支援語言 | 12 種：英、德、西、法、日、葡、阿拉伯、捷克、義、韓、荷、**中文（Ollama 頁寫 Simplified）** | 模型卡 metadata（`zh`）、Ollama library 頁 |
| 繁體中文 | **未能確認**：官方只列「中文（簡體）」，沒有提到繁體。詞彙表（XLM-R）涵蓋繁體字，但訓練資料以簡體為主的可能性高，繁中檢索品質**沒有公開數據**，要靠 ticket 12 的 20 題自己量 | — |

**對本專案的意義**

- `.env` 的 `EMBEDDING_MODEL` 預設 `granite-embedding:278m`。寫成 `granite-embedding` 會拉到英文版 30M 模型，中文檢索會很差但不會報錯，這是最容易踩的坑。
- 512 token 上限：D25 的切塊上限是 500「字」（字元，見 `rag/chunking.py`）。中文在 XLM-R 的 tokenizer 下大約每 1～2 個字一個 token，表格的 `|` 也會占 token，所以 500 字的切塊**可能**接近 512 token。Ollama `/api/embed` 預設 `truncate: true`，超過會被默默截掉尾巴。雲端沒有 tokenizer 可以實測，**未驗證**；ticket 12 評估時要確認（`/api/embed` 的回應有 `prompt_eval_count` 可以看 token 數）。
- 較新的 **Granite Embedding Multilingual R2**（例如 `granite-embedding-311m-multilingual-r2`，768 維、ModernBERT 架構、Gemma 3 tokenizer、Apache 2.0）已在 Hugging Face 發布；Ollama 官方 library 是否有對應 tag **未能確認**（搜尋只看到 `ibm/granite-embedding` 這個命名空間另有 107m、125m 等 tag，內容未確認）。可列為 ticket 12 的候選，換模型只需改 `EMBEDDING_MODEL`。

來源：
- [Ollama library：granite-embedding](https://ollama.com/library/granite-embedding)、[tags](https://ollama.com/library/granite-embedding/tags)、[278m](https://ollama.com/library/granite-embedding:278m)
- [Hugging Face：ibm-granite/granite-embedding-278m-multilingual](https://huggingface.co/ibm-granite/granite-embedding-278m-multilingual)
- [IBM：Granite Embedding Models 產品指南](https://www.ibm.com/architectures/product-guides/granite-embedding)
- [Granite Embedding Models（arXiv 2502.20204）](https://arxiv.org/html/2502.20204v1)
- [Replicate：granite-embedding-278m-multilingual](https://replicate.com/ibm-granite/granite-embedding-278m-multilingual)
- [Docker Hub：ai/granite-embedding-multilingual](https://hub.docker.com/r/ai/granite-embedding-multilingual)
- [Hugging Face：granite-embedding-311m-multilingual-r2](https://huggingface.co/ibm-granite/granite-embedding-311m-multilingual-r2)、[Granite Embedding Multilingual R2（arXiv 2605.13521）](https://arxiv.org/pdf/2605.13521)

## 2. snowflake-arctic-embed2（Snowflake）

| 項目 | 查到的內容 | 可信度 |
|---|---|---|
| Ollama 名稱 | `snowflake-arctic-embed2:568m`（`ollama pull snowflake-arctic-embed2:568m`） | 搜尋摘錄 Ollama library 頁 |
| 對應的原始模型 | `Snowflake/snowflake-arctic-embed-l-v2.0`（large） | 第三方說明；Ollama 頁的 568M 與 large 版的參數量一致 |
| 參數／維度 | 568M（非 embedding 參數 303M）、**1024 維** | Hugging Face 模型卡 |
| 授權 | Apache 2.0 | 模型卡 |
| **基底權重** | **源自 BAAI 的 `bge-m3-retromae`**。Arctic-Embed 2.0 論文：medium 版用 `gte-multilingual-mlm-base` 初始化，**large 版用 RetroMAE 預訓練的 BGE-M3 checkpoint（bge-m3-retromae）初始化**；Snowflake 的模型卡也寫「builds on BAAI/bge-m3-retromae」 | 論文（Snowflake 官方作者）＋官方模型卡，兩個一手來源一致 |
| bge-m3-retromae 是什麼 | BAAI 發布的預訓練 checkpoint：把 xlm-roberta 的長度延伸到 8192，再用 RetroMAE 繼續預訓練（不是微調後的 bge-m3 本身，但同一個機構、同一條血統） | BAAI 的 Hugging Face 模型卡 |

順帶一提：medium 版（`snowflake-arctic-embed-m-v2.0`）的基底 `gte-multilingual-mlm-base` 來自阿里巴巴（Alibaba-NLP），同樣是中國機構，所以 arctic-embed 2.0 的兩個尺寸都不符合 ADR-001。

來源：
- [Arctic-Embed 2.0: Multilingual Retrieval Without Compromise（arXiv 2412.04506）](https://arxiv.org/html/2412.04506v2)
- [Hugging Face：Snowflake/snowflake-arctic-embed-l-v2.0](https://huggingface.co/Snowflake/snowflake-arctic-embed-l-v2.0)
- [Hugging Face：BAAI/bge-m3-retromae](https://huggingface.co/BAAI/bge-m3-retromae)
- [Ollama library：snowflake-arctic-embed2:568m](https://ollama.com/library/snowflake-arctic-embed2:568m)
- [Hugging Face：Alibaba-NLP/gte-multilingual-mlm-base](https://huggingface.co/Alibaba-NLP/gte-multilingual-mlm-base)（medium 版的基底）
- [Snowflake 工程部落格：Arctic Embed 2.0](https://www.snowflake.com/en/blog/engineering/snowflake-arctic-embed-2-multilingual/)

## 3. BAAI 是否在美國商務部實體清單（Entity List）上

| 項目 | 查到的內容 | 可信度 |
|---|---|---|
| 是否列入 | **是**。美國商務部工業與安全局（BIS）的最終規則「Additions to the Entity List」把 **Beijing Academy of Artificial Intelligence（BAAI，北京智源人工智慧研究院）** 與 Beijing Innovation Wisdom Technology Co., Ltd. 列在中國項下 | 聯邦公報（Federal Register）原文，經搜尋摘錄 |
| 日期 | 生效日 **2025-03-25**，刊登於 2025-03-28 的聯邦公報（Vol. 90, No. 59，FR Doc. 2025-05427） | 聯邦公報；BIS 新聞稿 2025-03-25 |
| 理由（官方說法） | 取得或試圖取得美國來源的物項，以支援中國的軍事現代化 | 聯邦公報 |
| BAAI 的回應 | 稱列入是「錯誤」，要求撤銷，自稱是非營利研究機構 | SCMP、Export Compliance Daily（2025-04） |
| 目前（2026-11）是否仍在清單上 | **未能確認**。搜尋沒有找到移除的公告，但雲端打不開 BIS 的清單查詢頁，無法確認現況 | — |

注意：實體清單管制的是「對該實體出口美國物項」，**使用 BAAI 公開釋出的模型權重在法律上是否受影響，不在本查證範圍，這裡不做法律判斷**。對本專案來說，它的意義是 ADR-001 寫的「面試觀感與合規風險」：面試官問「你的 embedding 從哪來」時，「源自美國實體清單上的機構」很難說明。

來源：
- [Federal Register 2025-05427（govinfo）](https://www.govinfo.gov/content/pkg/FR-2025-03-28/html/2025-05427.htm)
- [BIS 新聞稿：Commerce Further Restricts China's Artificial Intelligence and Advanced Computing Capabilities（2025-03-25）](https://www.bis.gov/press-release/commerce-further-restricts-chinas-artificial-intelligence-advanced-computing-capabilities)
- [SCMP：Beijing research lab says inclusion in export control list undermines global AI cooperation](https://www.scmp.com/tech/tech-war/article/3303997/beijing-research-lab-says-inclusion-export-control-list-undermines-global-ai-cooperation)
- [Export Compliance Daily：Chinese AI Academy Asks to Be Removed From Entity List（2025-04-02）](https://exportcompliancedaily.com/news/2025/04/02/Chinese-AI-Academy-Asks-to-Be-Removed-From-Entity-List-2504010011)
- 確認現況請查 BIS 的 Entity List（15 CFR Part 744 Supplement No. 4）或 [Consolidated Screening List](https://www.trade.gov/consolidated-screening-list)

## 4. Ollama `/api/embed` 的格式（實作依據）

- 請求：`POST {OLLAMA_BASE_URL}/api/embed`，JSON `{"model": "granite-embedding:278m", "input": ["文字一", "文字二"]}`。`input` 可以是單一字串或字串陣列；選填 `truncate`（預設 true，超過模型長度就截斷）、`dimensions`、`keep_alive`、`options`。
- 回應：`{"model": "...", "embeddings": [[...], [...]], ...}`，`embeddings` 依輸入順序，每個輸入一個向量；另有 `prompt_eval_count`（輸入的 token 數）等欄位。官方文件說回傳的向量已做 L2 正規化（長度 1）。
- 舊的 `/api/embeddings`（單一 `prompt`、回傳單一 `embedding`）是另一個端點，本專案不用。
- 核對方式：官方 Python client `ollama` 0.6.3 的原始碼（`_client.py` 呼叫 `/api/embed`；`_types.py` 的 `EmbedRequest` 有 `input: Union[str, Sequence[str]]`、`EmbedResponse` 有 `embeddings: Sequence[Sequence[float]]`），以及 [Ollama API 文件：Generate embeddings](https://docs.ollama.com/api/embed)、[Embeddings 說明](https://docs.ollama.com/capabilities/embeddings)（經搜尋摘錄）。
- **雲端未驗證**：雲端無法下載任何模型，真的呼叫只在擁有者本機做（`docs/setup-guide.md`「SOP 向量索引與檢索」、`pytest -m ollama`）。

## 5. 依 ADR-001 的判斷

| 模型 | 來源 | 依 ADR-001 | ticket 12 |
|---|---|---|---|
| `granite-embedding:278m` | IBM（美國），Apache 2.0 | 可用 | **主力候選**（D24 暫定） |
| `snowflake-arctic-embed2:568m` | Snowflake（美國）微調，**基底權重為 BAAI 的 bge-m3-retromae** | **不可用**（ADR-001 明文排除「基底權重源自中國機構的衍生模型」；BAAI 另在美國實體清單上） | **不納入**，除非擁有者在檢查點破例 |
| granite multilingual R2（311m／97m） | IBM，Apache 2.0 | 可用 | 選做候選；Ollama 名稱未確認 |
| Voyage AI（雲端） | 美國公司 | 可用 | 選做的雲端對照（D24），需要 API key |
| bge-m3 | BAAI | 不可用 | 只在 D24／D40 檢查點由擁有者決定是否破例 |

**建議（最終由擁有者在 D24／D40 檢查點決定）**：ticket 12 的比較改為「granite-embedding:278m vs（選做）Voyage AI」，外加「標題切塊 vs 固定長度切塊」。arctic-embed2 實質上是 bge-m3 的同源模型，若擁有者想知道「不用中國模型付出了多少檢索品質」，可以把 arctic 或 bge-m3 當成**只在本機量測、不進主線**的參考上限，並在面試時把這個取捨講清楚；這屬於推翻原則的決定，不由本票做。
