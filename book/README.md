# 《机械设计手册》第六版 · HTML 影印阅读器

用浏览器直接打开 `index.html`（或仓库根目录的 `index.html`）即可阅读，无需服务器、无需联网（字体走 CDN，断网时回退到系统字体）。数据全部以 `<script src>` 相对路径加载，`file://` 双击可用。

## 目录结构

```
book/
├── index.html        阅读器（单页应用：首页书库 + 阅读器，原生 JS/CSS 内联）
├── pages/            8512 页页面图像（150 dpi 1-bit PNG，页码 1 起、4 位补零）
│   └── v1 … v5/      第 1–5 卷；第 1 页为彩色封面
├── data/             前端数据（由 build/ 下的脚本生成）
│   ├── manifest.js   书名/统计 + 各卷 前置页、篇、章、节、小节、页码与印刷页码表
│   ├── captions.js   图表题注索引（表 5874、图 1623）
│   ├── refs-1..5.js  正文中「表 x-y-z / 图 x-y-z」引用的页内坐标（百分比）
│   └── text-1..5.js  OCR 文字层（每卷一整串，页间以 \x01 分隔，按需懒加载用于搜索）
└── build/            构建脚本（Python 3 + PyMuPDF + Pillow）
    ├── common.py     路径、文本规范化、页码解析、行聚类等公共工具
    ├── extract.py    逐卷解析 PDF：书签、印刷目录、页码映射、题注与引用、OCR 文本
    ├── merge.py      合并 5 卷 → data/*.js
    ├── render.py     逐页渲染 1-bit PNG 到 pages/
    └── out/          extract.py 的中间结果（vol1..5.json）
```

## 重新生成

在本目录下执行（需先 `pip install pymupdf pillow`）：

```powershell
cd book\build
python extract.py     # 5 进程并行，约 30 秒，输出 out/vol*.json
python merge.py       # 合并生成 data/*.js
python render.py      # 12 进程并行渲染 8512 页，约 2 分钟；已存在的页会跳过；第 1 页（封面）为彩色
```

`render.py` 以 150 dpi 灰度渲染后按阈值 165 二值化为 1-bit PNG（平均 20–35 KB/页，全书约 190 MB）。

## 前端数据约定（改阅读器时参考）

- `window.BOOK_MANIFEST.volumes[i]`：`{id, name, pages, dims:[w,h], dimsOver:[[起,止,w,h]…], labels:[每页印刷页码或""], front:[…], parts:[…]}`
- 章节点：`{lv, num, title, page, end, label, children}`；`num == null` 的节点为「参考文献」；页码均为 PDF 页码（1 起）。
- `window.BOOK_CAPTIONS[i]`：`{k:'表'|'图', n:'1-1-4', t:题名, v:卷, p:PDF页, l:印刷页}`
- `window.BOOK_REFS[v][page]`：`[[x0%,y0%,x1%,y1%,目标卷,目标页,'表1-1-4'], …]`（相对页面宽高的百分比）
- `window.BOOK_TEXT[v]`：`"\x01"` 分隔的逐页 OCR 文本（空串表示前置页）。

## 在线访问（GitHub Pages）

已部署到 fork 仓库 `ZorroYanBo/handbook-of-mechanical-design` 的 `gh-pages` 分支（因原仓库无推送权限），地址：

- 入口（自动跳到阅读器）：<https://zorroyanbo.github.io/handbook-of-mechanical-design/>
- 阅读器：<https://zorroyanbo.github.io/handbook-of-mechanical-design/book/index.html>
- 深链示例：`…/book/index.html#/read/2/900`（第 2 卷 PDF 第 900 页）

`gh-pages` 分支结构（站点根目录 = 分支根）：

```
gh-pages/
├── .nojekyll              关闭 Jekyll，否则 8512 个页面图会被忽略
├── index.html             仓库根跳转页 → book/index.html
├── 机械设计手册 第六版 第1卷.PDF … 第5卷.PDF   原件（普通 git 对象，非 LFS）
└── book/                  与本地 book/ 相同的 index.html、pages/、data/、build/
```

要点：

- **原仓库的 PDF 是 Git LFS 对象**，GitHub 网页（blob 页）打开显示 `Unable to render code block`，`raw.githubusercontent.com` 只返回 133 字节的 LFS 指针文本，`media.githubusercontent.com` 返回 `application/octet-stream` + `nosniff` 只能下载。所以要让「PDF 原件」能在线直接预览，`gh-pages` 分支里放了 5 卷 PDF 的**普通副本**（该分支没有 `.gitattributes`，`git check-attr filter` 为 unspecified，不会走 LFS）。
- 阅读器里的「PDF 原件」链接（书架卡片右下、阅读器顶栏 `PDF`）使用相对路径 `../<原文件名>`。本地双击 `book/index.html` 时指向仓库根目录的 PDF；Pages 上指向站点根的 PDF，同一份 HTML 无需改动。如需换地址，可在页面里预先定义 `window.BOOK_PDF = {1:'…', …, 5:'…'}` 覆盖。
- 更新站点：把改动过的文件同步到 `gh-pages` 分支的 `book/` 后提交推送即可，例如
  `git push https://github.com/ZorroYanBo/handbook-of-mechanical-design.git HEAD:gh-pages`（需在 `gh-pages` 分支的 worktree 中操作）。
- GitHub Pages 对 `.pdf` 返回 `Content-Type: application/pdf`、支持 Range，桌面 Chrome/Edge/Firefox 与 iOS Safari 可页内预览；Android Chrome 无内置 PDF 阅读器，会先下载再交给外部应用打开——这是浏览器差异，不是链接问题。
- 站点约 500 MB（页面图 ~190 MB + PDF ~289 MB），超出 Pages「建议 ≤1 GB」以内；仓库每月 100 GB 软性带宽额度，仅供个人/小范围分享够用。

## 已知限制

- 正文为原书影印图像，**不做文字重排**；OCR 文字层只用于搜索与定位，个别识别误差（全角/半角、上下标）以页面图像为准。
- 图表题注约 16% 未能从 OCR 中提取到题名，索引中显示为「（原书未提取到题名）」，编号与页码仍可定位。
- 1649 处引用因被引图表不在题注索引中或指向卷外，未能生成热区；14 处编号重复按首个匹配处理。