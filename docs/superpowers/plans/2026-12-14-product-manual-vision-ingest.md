# 产品说明书图文入库（Qwen-VL 视觉解析）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal：** 让 `product_guide` 分类的键盘说明书 PDF 经过"按栏截图 + Qwen-VL"解析后，以图标转文字、插图带说明、可附原图的形式写入知识库，并由新的"产品使用咨询"智能体检索作答。

**Architecture：** 在 `RAGPipeline.ingest_document` 里按 `doc.category` 分流。`product_guide` 文档的处理链路如下：

1. 用 PyMuPDF 渲染页面并等宽切栏；
2. `QwenVLManualReader` 逐栏输出结构化章节；
3. 合并跨栏章节；
4. 裁图上传 MinIO；
5. `build_manual_chunks` 生成父子块，复用原有的 Milvus 与 PostgreSQL 双写逻辑。

在线侧新增 `product_guide` 意图、`retrieve_product_guide` 工具和顾问智能体。

**Tech Stack：** Python 3.12、uv、PyMuPDF、openai（DashScope 兼容模式 / `qwen3-vl-plus`）、minio、SQLAlchemy、Milvus、LangGraph、Vue 3（sz-admin）

**Spec：** [docs/superpowers/specs/2026-12-14-product-manual-vision-ingest-design.md](../specs/2026-12-14-product-manual-vision-ingest-design.md)

## Global Constraints

- 所有命令在 `sz-agent/` 目录下执行，测试命令统一为 `uv run --extra dev pytest …`。
- 新增依赖只有 `pymupdf`、`minio`、`openai` 三个（`openai` 需显式声明），通过 `uv add` 写入 `pyproject.toml` 和 `uv.lock`。
- Milvus Schema、`_OUTPUT_FIELDS` 和子块的 13 个 metadata 键保持不变，键名与 `pipeline._chunk` 完全一致。
- 新的数据库列只能是 `kb_documents.panels_per_page INTEGER NOT NULL DEFAULT 1`，通过 `init_database()` 里的 `ALTER TABLE kb_documents ADD COLUMN IF NOT EXISTS panels_per_page INTEGER NOT NULL DEFAULT 1` 补齐（仅在 PostgreSQL 方言下执行）。
- `panels_per_page` 的合法取值为 1–6。
- bbox 统一采用 `[x1, y1, x2, y2]` 格式，取值为 0–1000 的相对坐标，基准是**单栏截图**。
- MinIO 对象键格式为 `kb-assets/{doc_id}/s{section_idx:02d}-f{figure_idx}.png`，清理时按前缀 `kb-assets/{doc_id}/` 删除。
- 公开 URL 的拼法为 `f"{KB_ASSET_PUBLIC_BASE_URL.rstrip('/')}/{key}"`。
- 非 `product_guide` 分类的文档处理行为不得发生任何变化，现有的 `tests/test_rag.py` 必须全部通过。
- 代码注释和日志使用中文，风格与现有代码保持一致。提交信息沿用仓库现有格式，例如 `feat(agent): …`。

## Review Focus

1. **Qwen 返回带 ```json 围栏的 JSON，或返回乱码**：带围栏时要能正确解析；乱码时重试一次，仍失败就用参考原文兜底，内容不能丢。对应 Task 3 的测试 `test_reader_retry_then_fallback`。
2. **bbox 越界、坐标颠倒或面积过小**：解析阶段要钳制到 0–1000 或直接丢弃，裁图时返回 `None`，整个入库流程不能中断。对应 Task 2 的 `test_crop_figure_rejects_degenerate_bbox` 和 Task 3 的 `test_parse_vision_response_clamps_and_drops_bbox`。
3. **MinIO 未配置**：入库照常成功，工具输出里不出现图片行。对应 Task 6 的 `test_manual_ingest_without_asset_store`。
4. **重新入库时旧图片残留，或重复调用 Qwen 产生费用**：重新入库前必须先按前缀删除旧图；`use_cached_markdown=True` 时不得再调用模型。对应 Task 6 的 `test_manual_ingest_end_to_end`。
5. **模型篡改或自行拼接图片 URL**：工具输出必须是可以原样复制的完整 `![说明](url)`，提示词里明确禁止拼接链接。对应 Task 8 的 `test_retrieve_product_guide_formats_images`。另外，上传时 `panels_per_page=0` 必须返回 422，对应 Task 7 的测试。

---

### Task 1: 配置、依赖与 `panels_per_page` 列

**Files:**
- Modify: `sz-agent/pyproject.toml`、`sz-agent/uv.lock`（通过 `uv add pymupdf minio openai` 修改）
- Modify: `sz-agent/app/core/config.py`（`RAGSettings` 新增字段）
- Modify: `sz-agent/.env.example`
- Modify: `sz-agent/app/rag/models.py`（`KbDocument` 新增列）
- Modify: `sz-agent/app/infra/database.py:54-59`（新增 ALTER 语句）
- Modify: `sz-agent/app/rag/repository.py:47-74`（`create` 方法新增参数）
- Modify: `sz-agent/app/modules/kb_admin/schemas.py`（`KbDocumentResponse` 新增 `panels_per_page: int = 1` 并在 `from_orm_model` 中赋值）
- Test: `sz-agent/tests/test_manual_ingest.py`（新建，本计划所有后端单测都写在这个文件里）

**Interfaces:**
- Produces：`RAGSettings` 新增以下字段（括号内为别名和默认值）：
  - `vl_model`（`QWEN_VL_MODEL`，`"qwen3-vl-plus"`）
  - `vl_timeout_seconds`（`QWEN_VL_TIMEOUT_SECONDS`，`120`）
  - `vl_high_resolution`（`QWEN_VL_HIGH_RES`，`True`）
  - `manual_render_dpi`（`MANUAL_RENDER_DPI`，`300`）
  - `kb_asset_endpoint`（`KB_ASSET_ENDPOINT`，`""`）
  - `kb_asset_access_key`（`KB_ASSET_ACCESS_KEY`，`""`）
  - `kb_asset_secret_key`（`KB_ASSET_SECRET_KEY`，`""`）
  - `kb_asset_bucket`（`KB_ASSET_BUCKET`，`"klackcraft"`）
  - `kb_asset_secure`（`KB_ASSET_SECURE`，`False`）
  - `kb_asset_public_base_url`（`KB_ASSET_PUBLIC_BASE_URL`，`""`）
- Produces：`KbDocument.panels_per_page: Mapped[int]`，默认值 1，`server_default=text("1")`。
- Produces：`KbDocumentRepository.create(..., panels_per_page: int = 1)`。

- [ ] **Step 1: 写失败测试**

```python
def test_rag_settings_vl_and_asset_defaults():
    from app.core.config import RAGSettings
    s = RAGSettings(_env_file=None)
    assert s.vl_model == "qwen3-vl-plus"
    assert s.manual_render_dpi == 300
    assert s.kb_asset_endpoint == ""
    assert s.kb_asset_bucket == "klackcraft"

async def test_kb_document_panels_per_page_default_and_create(tmp_path):
    # 参照 test_rag.py 的 sqlite + create_all 写法建库
    ...
    doc = await KbDocumentRepository(session).create(title="t", category="product_guide", panels_per_page=4)
    assert doc.panels_per_page == 4
    doc2 = await KbDocumentRepository(session).create(title="t2", category="mall_policy")
    assert doc2.panels_per_page == 1
```

- [ ] **Step 2: 运行测试，确认失败**
  Run: `uv run --extra dev pytest tests/test_manual_ingest.py -v`
  Expected: FAIL（`RAGSettings` 没有 `vl_model` 属性）
- [ ] **Step 3: 实现**
  执行 `uv add pymupdf minio openai`，补齐上面列出的字段、列、ALTER 语句、`create` 参数和响应字段，并在 `.env.example` 的 RAG 配置段落里加上新的环境变量，附中文注释。
- [ ] **Step 4: 运行测试，确认通过**
  Run: `uv run --extra dev pytest tests/test_manual_ingest.py tests/test_rag.py -v`
  Expected: 全部 PASS
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): 新增 Qwen-VL 与知识库图片存储配置及文档分栏字段"`

---

### Task 2: 页面渲染、等宽切栏与裁图

**Files:**
- Create: `sz-agent/app/rag/manual_pages.py`
- Create: `sz-agent/tests/manual_fixtures.py`（测试用的假 PDF 生成器）
- Test: `sz-agent/tests/test_manual_ingest.py`

**Interfaces:**
- Produces：

```python
@dataclass(slots=True, frozen=True)
class PanelImage:
    page: int                     # 1-based
    panel: int                    # 1-based，从左到右
    rect: tuple[float, float, float, float]  # PDF 坐标 (x0, y0, x1, y1)
    jpeg: bytes                   # 发给 VLM 的截图（jpg_quality=90）
    reference_text: str           # 该栏矩形内的 PDF 文本层文字

def render_panels(pdf_path: Path, panels_per_page: int, *, dpi: int = 300) -> list[PanelImage]
def crop_figure(pdf_path: Path, panel: PanelImage, bbox: tuple[int, int, int, int], *, dpi: int = 300) -> bytes | None
```

- 测试辅助函数：`make_folded_pdf(path: Path, *, panels: int = 4, pages: int = 1) -> Path`。用 reportlab 生成 842×400pt 的横版页面，第 i 栏的中央写入文字 `PANEL-{page}-{i}`。

- [ ] **Step 1: 写失败测试**

```python
def test_render_panels_splits_equal_strips_with_reference_text(tmp_path):
    pdf = make_folded_pdf(tmp_path / "m.pdf", panels=4)
    panels = render_panels(pdf, 4, dpi=72)
    assert [(p.page, p.panel) for p in panels] == [(1, 1), (1, 2), (1, 3), (1, 4)]
    for i, p in enumerate(panels, start=1):
        assert f"PANEL-1-{i}" in p.reference_text
        assert all(f"PANEL-1-{j}" not in p.reference_text for j in range(1, 5) if j != i)
        assert abs((p.rect[2] - p.rect[0]) - 842 / 4) < 0.5
        assert p.jpeg[:2] == b"\xff\xd8"

def test_render_panels_single_panel_and_invalid_count(tmp_path):
    pdf = make_folded_pdf(tmp_path / "m.pdf", panels=4)
    assert len(render_panels(pdf, 1, dpi=72)) == 1
    with pytest.raises(ValueError):
        render_panels(pdf, 0, dpi=72)
    with pytest.raises(ValueError):
        render_panels(pdf, 7, dpi=72)

def test_crop_figure_returns_png_and_rejects_degenerate_bbox(tmp_path):
    pdf = make_folded_pdf(tmp_path / "m.pdf", panels=4)
    panel = render_panels(pdf, 4, dpi=72)[1]
    assert crop_figure(pdf, panel, (0, 0, 500, 500), dpi=72)[:4] == b"\x89PNG"
    assert crop_figure(pdf, panel, (0, 0, 5, 5), dpi=72) is None        # 面积 < 栏面积 1%
    assert crop_figure(pdf, panel, (600, 600, 400, 400), dpi=72) is None  # 坐标颠倒
```

- [ ] **Step 2: 运行测试，确认失败**（ImportError）
- [ ] **Step 3: 实现**
  - 切栏：用 `pymupdf.open` 打开文档，第 i 栏的矩形为 `x0 = W*(i-1)/n`，用 `page.get_pixmap(clip=rect, dpi=dpi).tobytes("jpeg", jpg_quality=90)` 渲染截图，用 `page.get_text("text", clip=rect)` 读取参考原文。
  - 裁图：先把 bbox 钳制到 0–1000，按栏矩形换算成 PDF 坐标，再用 `get_pixmap(clip=…, dpi=dpi).tobytes("png")` 输出。出现以下任一情况时返回 `None`：`x2 <= x1`、`y2 <= y1`、钳制后面积不足栏面积的 1%。
- [ ] **Step 4: 运行测试，确认通过**
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): 新增说明书页面等宽分栏渲染与插图裁剪"`

---

### Task 3: Qwen-VL 逐栏解析与跨栏合并

**Files:**
- Create: `sz-agent/app/rag/manual_vision.py`
- Test: `sz-agent/tests/test_manual_ingest.py`

**Interfaces:**
- Consumes：`PanelImage`（来自 Task 2）、`settings.rag.vl_*`、`settings.rag.dashscope_api_key/base_url`
- Produces：

```python
@dataclass(slots=True)
class ManualFigure:
    bbox: tuple[int, int, int, int]
    caption: str
    show_to_user: bool
    page: int
    panel: int

@dataclass(slots=True)
class ManualSection:
    title: str
    subsection: str
    body: str
    questions: list[str]
    keys: list[str]
    figures: list[ManualFigure]
    continues_previous: bool
    page: int
    panel: int

MANUAL_VISION_PROMPT: str
def parse_vision_response(raw: str, *, page: int, panel: int) -> list[ManualSection]   # 无效 JSON 时抛出 ValueError
def merge_continuations(sections: list[ManualSection]) -> list[ManualSection]

class QwenVLManualReader:
    def __init__(self, *, client: Any | None = None, model: str | None = None) -> None
    async def read_panel(self, panel: PanelImage, *, doc_title: str) -> list[ManualSection]
```

`MANUAL_VISION_PROMPT` 的原文如下（这是规格写死的文案，必须一字不差）：

```text
你是键盘产品说明书的结构化整理员。输入是说明书某一栏的高清截图，以及这一栏 PDF 文本层的「参考原文」（可能缺图标、顺序错乱，但文字准确）。
请输出这一栏的内容，要求：
1. 文字以参考原文为准，不得编造原文和图片里都没有的参数、组合键、数值。
2. 句子中的图标必须改写为文字并保留图标含义，例如「拨动到【USB有线档（⊇图标）】档位」「【2.4G档（WiFi图标）】」「【蓝牙档（BT）】」。
3. 按键组合图写成「FN + 右Ctrl」这类文字；表格写成 Markdown 表格。
4. 带信息的插图（键盘俯视图标注、按键位置、接口位置、配件图等）在 figures 中给出：bbox 为 [x1,y1,x2,y2]，相对本截图的 0-1000 坐标，需包含图中的标注文字；caption 用一两句话写清图里的全部信息；show_to_user 表示这张图是否值得直接发给用户看（单个按键图标、装饰图为 false）。
5. 封面、品牌 logo、页脚 INSTRUCTIONS 条、口号等纯装饰内容不要输出。
6. 按说明书的章节编号切分 sections：title 为章节标题（含编号，如「03 连接模式」）；章节内有小标题（如「USB有线模式」「2.4G无线模式」）时，每个小标题单独一个 section，title 相同，subsection 填小标题。
7. 如果这一栏开头的内容是上一栏章节的延续（没有新章节标题），该 section 的 continues_previous 为 true，title 填你判断的所属章节。
8. questions 给出 3-5 条用户可能的口语化问法；keys 列出该段出现的组合键（如「FN+4」「FN+右Ctrl」）。
只输出 JSON，不要任何解释，格式：
{"sections":[{"title":"","subsection":"","body":"","questions":[],"keys":[],"continues_previous":false,"figures":[{"bbox":[0,0,0,0],"caption":"","show_to_user":true}]}]}
这一栏若只有装饰内容，输出 {"sections":[]}。
```

请求格式（`client` 为 `openai.AsyncOpenAI`，使用 DashScope 兼容地址和 `vl_timeout_seconds` 超时）：

- `messages=[{"role": "system", "content": MANUAL_VISION_PROMPT}, {"role": "user", "content": [{"type": "text", "text": f"文档：{doc_title}\n位置：第{page}页第{panel}栏\n参考原文：\n{reference_text}"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,…"}}]}]`
- `temperature=0`
- 当 `vl_high_resolution` 为真时，追加 `extra_body={"vl_high_resolution_images": True}`

**合并规则：** 如果某个章节的 `continues_previous=True`，并且前面已经有章节，就把它的 `body`（以 `\n\n` 连接）、`questions` 和 `keys`（去重并保持顺序）、`figures` 并入前一个章节；如果前面没有章节，就当作新章节处理。

- [ ] **Step 1: 写失败测试**

```python
def test_parse_vision_response_handles_fence_and_defaults():
    raw = '```json\n{"sections":[{"title":"03 连接模式","subsection":"USB有线模式","body":"拨到【USB有线档（⊇图标）】档位"}]}\n```'
    [s] = parse_vision_response(raw, page=1, panel=2)
    assert (s.title, s.subsection, s.page, s.panel) == ("03 连接模式", "USB有线模式", 1, 2)
    assert s.questions == [] and s.keys == [] and s.figures == [] and s.continues_previous is False

def test_parse_vision_response_clamps_and_drops_bbox():
    raw = '{"sections":[{"title":"02 设置","body":"x","figures":[{"bbox":[-10,20,1200,900],"caption":"俯视图","show_to_user":true},{"bbox":[500,500,400,600],"caption":"坏框"}]}]}'
    [s] = parse_vision_response(raw, page=1, panel=2)
    assert [f.bbox for f in s.figures] == [(0, 20, 1000, 900)]
    assert s.figures[0].page == 1 and s.figures[0].panel == 2

def test_parse_vision_response_rejects_invalid_json():
    with pytest.raises(ValueError):
        parse_vision_response("抱歉我无法识别", page=1, panel=1)

def test_merge_continuations():
    a = _section("03 连接模式", body="A", keys=["FN+4"], page=1, panel=2)
    b = _section("03 连接模式", body="B", keys=["FN+4", "FN+1"], continues=True, page=1, panel=3)
    first = _section("04 充电", body="C", continues=True, page=1, panel=4)
    assert [x.body for x in merge_continuations([first])] == ["C"]
    [m] = merge_continuations([a, b])
    assert m.body == "A\n\nB" and m.keys == ["FN+4", "FN+1"]

async def test_reader_sends_image_and_reference_text():
    client = _fake_openai(['{"sections":[]}'])
    out = await QwenVLManualReader(client=client, model="qwen3-vl-plus").read_panel(_panel(ref="参考文字"), doc_title="V98Pro V3")
    assert out == []
    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "qwen3-vl-plus" and kwargs["temperature"] == 0
    user = kwargs["messages"][1]["content"]
    assert "参考原文：\n参考文字" in user[0]["text"]
    assert user[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")

async def test_reader_retry_then_fallback():
    ok = await QwenVLManualReader(client=_fake_openai(["坏", '{"sections":[{"title":"05 电量","body":"b"}]}'])).read_panel(_panel(), doc_title="d")
    assert [s.title for s in ok] == ["05 电量"]
    fb = await QwenVLManualReader(client=_fake_openai(["坏", "还是坏"])).read_panel(_panel(page=1, panel=2, ref="原文"), doc_title="d")
    assert [(s.title, s.body) for s in fb] == [("第1页第2栏", "原文")]
    empty = await QwenVLManualReader(client=_fake_openai(["坏", "坏"])).read_panel(_panel(ref="  "), doc_title="d")
    assert empty == []
```

（`_fake_openai(contents)` 是一个 `SimpleNamespace`，其 `chat.completions.create` 是按顺序返回 `choices[0].message.content` 的 `AsyncMock`；`_panel` 和 `_section` 是构造测试数据的小工厂函数。这三个辅助函数都写在测试文件内。）

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现**
  解析时先去掉 ```json 围栏，再截取第一个 `{` 到最后一个 `}` 之间的内容做 `json.loads`。字段类型不对时套用默认值；`sections` 中不是对象的元素直接跳过。兜底时记录 `logger.warning`。
- [ ] **Step 4: 运行测试，确认通过**
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): 新增 Qwen-VL 说明书逐栏结构化解析与跨栏合并"`

---

### Task 4: MinIO 图片存储

**Files:**
- Create: `sz-agent/app/rag/asset_store.py`
- Test: `sz-agent/tests/test_manual_ingest.py`

**Interfaces:**
- Produces：

```python
class AssetStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> str: ...   # 返回公开 URL
    def delete_prefix(self, prefix: str) -> None: ...

class MinioAssetStore:
    def __init__(self, *, endpoint: str, access_key: str, secret_key: str, bucket: str,
                 public_base_url: str, secure: bool = False, client: Any | None = None) -> None

def build_asset_store(rag_settings: RAGSettings | None = None) -> AssetStore | None   # endpoint 为空时返回 None
```

- [ ] **Step 1: 写失败测试**

```python
def test_minio_asset_store_put_and_delete_prefix():
    fake = MagicMock()
    fake.list_objects.return_value = [SimpleNamespace(object_name="kb-assets/d/s00-f0.png")]
    store = MinioAssetStore(endpoint="127.0.0.1:9000", access_key="a", secret_key="b", bucket="klackcraft",
                            public_base_url="http://127.0.0.1:9000/klackcraft/", client=fake)
    url = store.put("kb-assets/d/s00-f0.png", b"png", "image/png")
    assert url == "http://127.0.0.1:9000/klackcraft/kb-assets/d/s00-f0.png"
    args, kwargs = fake.put_object.call_args
    assert args[:2] == ("klackcraft", "kb-assets/d/s00-f0.png") and kwargs["length"] == 3 and kwargs["content_type"] == "image/png"
    store.delete_prefix("kb-assets/d/")
    fake.list_objects.assert_called_with("klackcraft", prefix="kb-assets/d/", recursive=True)
    fake.remove_object.assert_called_with("klackcraft", "kb-assets/d/s00-f0.png")

def test_build_asset_store_none_when_unconfigured():
    assert build_asset_store(RAGSettings(_env_file=None)) is None
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现**
  使用 `minio.Minio(endpoint, access_key, secret_key, secure=secure)`；`put` 时把数据包成 `io.BytesIO` 后上传。
- [ ] **Step 4: 运行测试，确认通过**
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): 新增知识库插图 MinIO 存储封装"`

---

### Task 5: 说明书章节转父子块

**Files:**
- Create: `sz-agent/app/rag/manual_chunker.py`
- Test: `sz-agent/tests/test_manual_ingest.py`

**Interfaces:**
- Consumes：`ManualSection` 和 `ManualFigure`（来自 Task 3）、`ParentChunk` / `ChildChunk` / `KbDocument`
- Produces：

```python
def build_manual_chunks(
    sections: list[ManualSection],
    *,
    doc: KbDocument,
    product_id: int | None,
    source: str,
    filename: str,
    figure_urls: dict[tuple[int, int], str],   # (section_idx, figure_idx) -> 公开 URL
    child_splitter: RecursiveCharacterTextSplitter,
) -> tuple[list[ParentChunk], list[ChildChunk], list[Document]]
```

**父块的组装规则：**

- `section_path = [doc.title, title] + ([subsection] if subsection else [])`
- `header = " > ".join(section_path)`
- 父块正文 = `header + "\n" + body`，后面跟上每张插图的一行 `"【图示】" + caption`（所有插图都写，不论 `show_to_user` 取值）
- `page` 取章节的 `page`
- `metadata_json` = 原有 7 个标准字段，再加上：
  - `images`：只包含 `show_to_user=True` 且 `figure_urls` 里有对应 URL 的插图，格式为 `[{"url", "caption"}]`
  - `questions`
  - `keys`
  - `panel`

**子块的组装规则：**

- 把父块正文去掉 header 后的部分交给 `child_splitter` 切分，每块内容为 `header + "\n" + 片段`。
- 如果章节有 `questions`，额外追加一个子块，内容为 `header + "\n常见问法：" + "；".join(questions)`。
- 子块的 metadata 键与 `pipeline._chunk` 中的 13 个键完全一致。
- `chunk_index` 在整份文档内从 0 开始连续编号，`total_chunks` 等于子块总数。

- [ ] **Step 1: 写失败测试**

```python
def test_build_manual_chunks_parent_child_and_images():
    doc = KbDocument(id=uuid4(), title="VGN V98Pro V3 说明书", category="product_guide")
    fig_show = ManualFigure(bbox=(0, 0, 500, 500), caption="键盘左侧模式开关位置", show_to_user=True, page=1, panel=2)
    fig_hide = ManualFigure(bbox=(0, 0, 300, 300), caption="FN 键图标", show_to_user=False, page=1, panel=2)
    sec = ManualSection(title="03 连接模式", subsection="USB有线模式", body="将模式开关拨动到【USB有线档（⊇图标）】档位。",
                        questions=["有线怎么连", "插线没反应"], keys=[], figures=[fig_show, fig_hide],
                        continues_previous=False, page=1, panel=2)
    url = "http://127.0.0.1:9000/klackcraft/kb-assets/x/s00-f0.png"
    parents, child_orms, child_docs = build_manual_chunks(
        [sec], doc=doc, product_id=None, source="s.pdf", filename="s.pdf",
        figure_urls={(0, 0): url}, child_splitter=RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50))
    [p] = parents
    assert p.section_path == ["VGN V98Pro V3 说明书", "03 连接模式", "USB有线模式"]
    assert p.content.startswith("VGN V98Pro V3 说明书 > 03 连接模式 > USB有线模式\n")
    assert "【图示】键盘左侧模式开关位置" in p.content and "【图示】FN 键图标" in p.content
    assert p.metadata_json["images"] == [{"url": url, "caption": "键盘左侧模式开关位置"}]
    assert p.metadata_json["questions"] == ["有线怎么连", "插线没反应"] and p.metadata_json["panel"] == 2
    assert p.category == "product_guide" and p.page == 1
    assert any(c.content.endswith("常见问法：有线怎么连；插线没反应") for c in child_orms)
    assert all(c.content.startswith("VGN V98Pro V3 说明书 > 03 连接模式 > USB有线模式\n") for c in child_orms)
    assert [d.metadata["chunk_index"] for d in child_docs] == list(range(len(child_docs)))
    assert {d.metadata["total_chunks"] for d in child_docs} == {len(child_docs)}
    assert all(d.metadata["parent_id"] == str(p.id) for d in child_docs)
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现** `build_manual_chunks`
- [ ] **Step 4: 运行测试，确认通过**
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): 新增说明书章节父子分块与图文 Metadata 组装"`

---

### Task 6: 接入 RAGPipeline（分流、缓存、审核 Markdown、清理）

**Files:**
- Modify: `sz-agent/app/rag/pipeline.py`（`__init__`、`ingest_document`、`delete_document`，新增 `_build_manual_chunks` 和 `_render_review_markdown`）
- Modify: `sz-agent/app/rag/__init__.py`（单例 Pipeline 注入 `QwenVLManualReader()` 和 `build_asset_store()`）
- Test: `sz-agent/tests/test_manual_ingest.py`

**Interfaces:**
- Consumes：Task 2–5 的全部产出。
- Produces：
  - `RAGPipeline.__init__(..., manual_reader: QwenVLManualReader | None = None, asset_store: AssetStore | None = None)`，原有参数不变。只有在处理 `product_guide` 文档时才懒加载默认 reader；`asset_store` 为 `None` 表示不上传图片。
  - `async def _build_manual_chunks(self, doc: KbDocument, *, product_id: int | None, use_cache: bool) -> tuple[list[ParentChunk], list[ChildChunk], list[Document], str]`，最后一个返回值是审核用的 Markdown。
  - `def manual_cache_dir(self, doc_id) -> Path`，返回 `self._storage_dir / "manual" / str(doc_id)`。

**`ingest_document` 的行为：** 当 `doc.category == "product_guide"` 时，用 `_build_manual_chunks` 替代"MinerU 解析 + 优化 + `_chunk`"这一段，审核 Markdown 写入 `optimized_cache_path`。后面的 Milvus 和 PostgreSQL 双写、状态更新逻辑保持不变。

**`_build_manual_chunks` 的执行顺序：**

1. 在线程中调用 `render_panels(doc.file_path, doc.panels_per_page, dpi=settings.rag.manual_render_dpi)`。
2. 逐栏处理：缓存文件为 `p{page}-{panel}.json`，内容是 `asdict` 后的章节列表。`use_cache=True` 且缓存文件存在时直接读取，否则调用 `read_panel` 并写入缓存。
3. 调用 `merge_continuations` 合并跨栏章节。
4. 如果配置了 `asset_store`：先执行 `delete_prefix(f"kb-assets/{doc.id}/")`，再对每张 `show_to_user` 插图调用 `crop_figure`（返回 `None` 时跳过），然后调用 `put(f"kb-assets/{doc.id}/s{si:02d}-f{fi}.png", png, "image/png")`。
5. 调用 `build_manual_chunks` 生成父子块。

**审核 Markdown 的格式：** 每个章节输出一段，格式为 `## {title}`，如有小节再加 `### {subsection}`，然后是 body、`> 【图示】caption`，以及有 URL 的插图对应的 `![caption](url)`。章节之间空一行。

**`delete_document`：** 额外执行 `asset_store.delete_prefix(f"kb-assets/{doc_id}/")`（仅在配置了存储时），并删除 `manual_cache_dir` 目录。

- [ ] **Step 1: 写失败测试**

```python
async def test_manual_ingest_end_to_end(tmp_path):
    # sqlite 建库；用 make_folded_pdf(panels=4) 生成假 PDF；doc 的 category 为 product_guide、panels_per_page 为 4
    reader = _FakeReader({  # (page, panel) -> sections
        (1, 1): [],
        (1, 2): [_section("03 连接模式", subsection="USB有线模式", body="拨到【USB有线档（⊇图标）】档位",
                          figures=[ManualFigure((0, 0, 600, 600), "键盘俯视图", True, 1, 2)], page=1, panel=2)],
        (1, 3): [_section("03 连接模式", subsection="USB有线模式", body="续写", continues=True, page=1, panel=3)],
        (1, 4): [_section("05 无线模式下电量查询", body="按住 FN + 右Ctrl", keys=["FN+右Ctrl"], page=1, panel=4)],
    })
    store = _FakeAssetStore()   # 记录调用顺序；put 返回 f"http://cdn/{key}"
    vs = _InMemoryVectorStore()  # from tests.test_rag import _InMemoryVectorStore
    pipeline = RAGPipeline(vs, parser=_ExplodingParser(), manual_reader=reader, asset_store=store,
                           session_factory=session_factory, storage_dir=tmp_path)
    updated, parents, children = await pipeline.ingest_document(doc.id)
    assert updated.status == "INDEXED" and len(parents) == 2
    assert "拨到【USB有线档（⊇图标）】档位\n\n续写" in parents[0].content
    assert store.calls[0] == ("delete_prefix", f"kb-assets/{doc.id}/")
    assert store.calls[1][:2] == ("put", f"kb-assets/{doc.id}/s00-f0.png")
    assert parents[0].metadata_json["images"] == [{"url": f"http://cdn/kb-assets/{doc.id}/s00-f0.png", "caption": "键盘俯视图"}]
    assert (tmp_path / "manual" / str(doc.id) / "p1-2.json").exists()
    review = pipeline._parser.optimized_cache_path(doc.id).read_text(encoding="utf-8")
    assert "## 03 连接模式" in review and "### USB有线模式" in review
    assert reader.calls == 4
    await pipeline.ingest_document(doc.id, use_cached_markdown=True)
    assert reader.calls == 4    # 读缓存，没有再调用模型

async def test_manual_ingest_without_asset_store(tmp_path):
    # 与上一个测试相同，但 asset_store=None
    ...
    assert updated.status == "INDEXED"
    assert all(p.metadata_json["images"] == [] for p in parents)

async def test_manual_delete_document_cleans_assets_and_cache(tmp_path):
    ...
    await pipeline.delete_document(doc.id)
    assert ("delete_prefix", f"kb-assets/{doc.id}/") in store.calls[-1:]
    assert not (tmp_path / "manual" / str(doc.id)).exists()
```

（`_ExplodingParser` 的 `parse_pdf` 一被调用就抛出 `AssertionError`，用来证明说明书流程没有调用 MinerU；它的 `raw_cache_path` 和 `optimized_cache_path` 沿用 `test_rag.py` 中 `_FakeParser` 的实现。）

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现**
- [ ] **Step 4: 运行新旧测试，确认通过**
  Run: `uv run --extra dev pytest tests/test_manual_ingest.py tests/test_rag.py -v`
  Expected: 全部 PASS
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): RAGPipeline 接入说明书视觉解析分支与图片清理"`

---

### Task 7: 上传接口、入库脚本与管理端表单

**Files:**
- Modify: `sz-agent/app/modules/kb_admin/router.py:183-266`（`upload_kb_document` 新增表单参数 `panels_per_page: int = Form(default=1, ge=1, le=6)`，并传给 `repo.create`）
- Modify: `sz-agent/scripts/ingest_rag.py`（`infer_document_metadata` 识别说明书；新增 `--panels-per-page` 参数）
- Modify: `sz-admin/src/api/types/shop_system/cs.ts:181-185`（`KbUploadDTO` 新增 `panelsPerPage?: number`；`KbDocumentRow` 新增 `panels_per_page?: number`）
- Modify: `sz-admin/src/api/modules/shop_system/cs.ts:203-213`（当 `panelsPerPage` 有值时执行 `formData.append('panels_per_page', String(panelsPerPage))`）
- Modify: `sz-admin/src/views/shop_system/csKnowledge/components/KbUploadDialog.vue`（仅在 `form.category === 'product_guide'` 时显示"每页栏数"输入框，范围 1–6，默认 1，提示文案为"折页说明书一页横排几栏就填几"）
- Test: `sz-agent/tests/test_manual_ingest.py`

**Interfaces:**
- Produces：`infer_document_metadata(Path)` 的判断规则：文件名 stem 中包含 `说明书`，或者小写后包含 `manual`，就返回 `(clean_title, "product_guide")`。这条规则要放在现有所有判断之前。
- Produces：`run_ingest(..., panels_per_page: int | None = None)`。不为 `None` 时，新建或更新文档都写入 `doc.panels_per_page`。

- [ ] **Step 1: 写失败测试**

```python
def test_infer_document_metadata_detects_manual():
    from scripts.ingest_rag import infer_document_metadata
    assert infer_document_metadata(Path("V98Pro V3-说明书-V1.1.pdf")) == ("V98Pro V3-说明书-V1.1", "product_guide")
    assert infer_document_metadata(Path("05_vgn_manual.pdf"))[1] == "product_guide"

async def test_upload_product_guide_with_panels_per_page(tmp_path):
    # 参照 test_rag.py 中 test_kb_admin_endpoints_and_chunk_viewer 的 app/依赖覆盖写法，并 patch 掉后台入库任务
    resp = await client.post("/internal/cs/admin/kb/documents/upload",
                             files={"file": ("m.pdf", pdf_bytes, "application/pdf")},
                             data={"category": "product_guide", "panels_per_page": "4"})
    assert resp.status_code == 200 and resp.json()["panels_per_page"] == 4
    bad = await client.post(..., data={"category": "product_guide", "panels_per_page": "0"})
    assert bad.status_code == 422
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现**（含管理端的三处修改）
- [ ] **Step 4: 验证**
  - Run: `uv run --extra dev pytest tests/test_manual_ingest.py -v`，Expected: PASS
  - Run: `cd ../sz-admin && npm run type-check`，Expected: 无报错
- [ ] **Step 5: 提交**
  `git commit -m "feat(admin,agent): 知识库上传支持说明书每页栏数并识别说明书分类"`

---

### Task 8: 产品使用咨询意图、检索工具与顾问智能体

**Files:**
- Modify: `sz-agent/app/agents/tools.py`（新增 `retrieve_product_guide`）
- Create: `sz-agent/app/agents/product_guide_advisor.py`
- Modify: `sz-agent/app/agents/schemas.py:7-14`（`Intent` 新增 `"product_guide"`）
- Modify: `sz-agent/app/agents/intent_router.py:14-23`（`SYSTEM_PROMPT` 新增一行意图说明）
- Modify: `sz-agent/app/agents/orchestrator.py:32-45, 157-182`（`route_node` 的返回类型 `Literal` 新增 `"product_guide"`；`add_node` / `add_edge` 新增该节点）
- Modify: `sz-agent/app/agents/__init__.py`（如果该文件有导出列表，同步补上）
- Test: `sz-agent/tests/test_manual_ingest.py`

**Interfaces:**
- Produces：

```python
@tool
async def retrieve_product_guide(query: str, k: int = 3) -> str
async def init_product_guide_advisor(*, use_checkpointer: bool = True, guest_mode: bool = False) -> CompiledStateGraph
```

**`retrieve_product_guide`：**

- 调用 `get_retriever().retrieve(query, k=max(1, min(k, 6)), categories=["product_guide"])`。
- 每个依据块的格式如下：

  ```
  【说明书依据 {i}】
  文档：《{clause_name}》
  章节：{section_path 用 " > " 连接}
  正文：
  {content}
  ```

- 如果 `parent.metadata_json` 里的 `images` 不为空，追加 `"可附图片（如需附图请原样复制整行）：\n" + "\n".join(f"![{caption}]({url})" …)`。
- 依据块之间用 `\n\n---\n\n` 分隔。
- 没有检索结果时返回：`未在产品说明书中检索到相关内容。请勿编造按键组合、参数或操作步骤，请如实告知用户并建议转人工客服确认。`

**意图说明行**（插在 `after_sales` 那一行之后）：

```
- product_guide：已购或在售键盘/外设的使用与设置问题，如有线/2.4G/蓝牙连接与配对、模式开关、组合键功能、灯效调节、充电与电量、休眠唤醒、驱动下载、按键/指示灯含义等说明书类问题（不涉及选购比较与退换货）
```

**顾问提示词要点**（写成 `PRODUCT_GUIDE_SYSTEM_PROMPT`，措辞由实现者决定，但必须包含以下四条规则）：

1. 涉及产品操作的问题必须先调用 `retrieve_product_guide` 再作答。如果用户没说型号，而检索结果里有多个型号，要先向用户确认型号。
2. 只能依据检索到的正文作答，严禁编造组合键、档位或参数。
3. 只有当问题涉及位置、外观或按键时，才在回答末尾附图，最多 2 张，**只能原样复制工具给出的 `![…](…)` 整行，严禁修改或自行拼接任何链接**。
4. 访客模式沿用 `GUEST_AFTER_SALES_ADDON` 的口径。

**模型初始化：** 与 `init_after_sales_advisor` 相同，使用 DeepSeek，`temperature=0.2`。

- [ ] **Step 1: 写失败测试**

```python
async def test_retrieve_product_guide_formats_images():
    parent = SimpleNamespace(clause_name="VGN V98Pro V3 说明书", section_path=["VGN V98Pro V3 说明书", "02 设置"],
                             content="模式开关在键盘左侧", metadata_json={"images": [{"url": "http://cdn/a.png", "caption": "键盘俯视图"}]})
    fake = SimpleNamespace(retrieve=AsyncMock(return_value=[SimpleNamespace(parent=parent, score=0.9, matched_children=[])]))
    with patch("app.agents.tools.get_retriever", return_value=fake):
        out = await retrieve_product_guide.ainvoke({"query": "模式开关在哪"})
    assert fake.retrieve.call_args.kwargs["categories"] == ["product_guide"]
    assert "【说明书依据 1】" in out and "章节：VGN V98Pro V3 说明书 > 02 设置" in out
    assert "![键盘俯视图](http://cdn/a.png)" in out

async def test_retrieve_product_guide_without_images_and_empty():
    # images=[] 时输出中不出现"可附图片"；检索结果为空时返回以"未在产品说明书中检索到"开头的文案
    ...

def test_route_node_routes_product_guide():
    with patch.object(global_router, "route", return_value=RouteResult(intent="product_guide", reason="说明书问题")):
        cmd = route_node({"messages": [HumanMessage(content="V98Pro V3 蓝牙怎么连")]})
    assert cmd.goto == "product_guide" and cmd.update["active_workflow"] == "product_guide"

async def test_customer_graph_has_product_guide_node():
    graph = await init_customer_agent(None, guest_mode=True)
    assert "product_guide" in graph.get_graph().nodes
```

- [ ] **Step 2: 运行测试，确认失败**
- [ ] **Step 3: 实现**
- [ ] **Step 4: 运行全部后端测试，确认通过**
  Run: `uv run --extra dev pytest -v`
  Expected: 全部 PASS
- [ ] **Step 5: 提交**
  `git commit -m "feat(agent): 新增产品使用咨询意图与说明书检索顾问智能体"`

---

### Task 9: 真实说明书端到端验收（需要真实密钥，人工执行）

**前置条件：** `.env` 中已配置 `DASHSCOPE_API_KEY`、`DEEPSEEK_API_KEY`，以及 `KB_ASSET_*`（指向本地 MinIO：endpoint 为 `127.0.0.1:9000`，`KB_ASSET_PUBLIC_BASE_URL=http://127.0.0.1:9000/klackcraft`，桶需设置为公开读）。PostgreSQL、Milvus、MinIO 均已启动。

- [ ] **Step 1：入库**
  先把 `V98Pro V3-说明书-V1.1.pdf` 复制到 `sz-agent/knowledge_docs/`，再运行：
  `uv run python -m scripts.ingest_rag --file "V98Pro V3" --panels-per-page 4 --force`
  Expected：日志显示"入库成功"，Qwen 共调用 8 次（2 页 × 4 栏）。
- [ ] **Step 2：审核 Markdown**
  在管理端打开该文档，查看 Markdown 并逐条核对：
  - "USB有线模式"小节含有"【USB有线档…】档位"，不再是"拨动到 档位"；
  - 包装清单 7 项的数量都是 `*1`（同键盘使用机械轴体为 `*3`），没有出现 `*15`；
  - 没有出现 INSTRUCTIONS、VGN logo、POWER ON 等噪音；
  - "02 设置"的图示说明写明了模式开关、指示灯、USB-C 接口的位置；
  - 08 组合键表格完整。
- [ ] **Step 3：图片**
  在 MinIO 的 `kb-assets/{doc_id}/` 下能看到键盘俯视图等插图，浏览器能直接打开，标注没有被裁掉。
- [ ] **Step 4：问答**
  在 sz-pc 的客服窗口依次提问：
  - "V98Pro V3 有线模式开关拨到哪"：回答需提到左侧开关和有线档，并附键盘俯视图；
  - "怎么查电量"：回答 `FN + 右Ctrl` 和三档颜色；
  - "蓝牙怎么切换到第二台设备"：回答短按 `FN+2`；
  - "WIN 键按了没反应"：回答 `FN+WIN` 解锁；
  - "这键盘支持 Mac 吗"：回答 `FN+S`。

  逐条确认没有编造内容，图片能正常显示。
- [ ] **Step 5：记录**
  把不合格的条目和对应的提示词调整记录到 spec 文档末尾的"验收记录"小节，然后提交：
  `git commit -m "docs: 记录 V98Pro V3 说明书视觉入库验收结果"`
