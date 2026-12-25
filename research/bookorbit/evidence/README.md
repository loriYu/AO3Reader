# 证据说明（BookOrbit 专项调研）

本目录是《NCM2.0_BookOrbit专项调研报告.md》的可复核证据材料。

## 1. 取证对象

- 仓库：https://github.com/bookorbit/bookorbit
- 研究版本（固定 commit）：`55b93f66276596337b985efc26140bdd4ac302a8`（主干，2026-12-25）
- 已发布基线 tag：`v3.13.0` = `c79c0a58346e229905ce894886e9cfe1333302fc`（2026-12-16），是上述 commit 的祖先（相隔 71 个提交）

## 2. 文件清单

`bookorbit-files.sha256.tsv`：35 个关键源码/文档文件的 HTTP 状态、字节数与 SHA256。

字段：`seq`、`path`、`http`、`bytes`、`sha256`（制表符分隔，首行为注释）。

全部 35 项均为 **HTTP 200**，且远端字节与本地克隆字节的 SHA256 完全一致（不一致项为 0）。

## 3. 复现方式

```bash
SHA=55b93f66276596337b985efc26140bdd4ac302a8
git clone https://github.com/bookorbit/bookorbit.git /tmp/bookorbit
git -C /tmp/bookorbit checkout "$SHA"

# 逐项核对：HTTP 状态 / 字节数 / SHA256
while IFS=$'\t' read -r seq path http bytes sha; do
  case "$seq" in \#*|seq) continue;; esac
  out="/tmp/ev/$(echo "$path" | tr '/' '_')"
  code=$(curl -sL -o "$out" -w "%{http_code}" \
    "https://raw.githubusercontent.com/bookorbit/bookorbit/$SHA/$path")
  size=$(stat -c%s "$out"); got=$(sha256sum "$out" | cut -d' ' -f1)
  printf "%s\t%s\t%s\t%s\t%s\n" "$path" "$code" "$size" "$got" \
    "$([ "$got" = "$sha" ] && echo SAME || echo DIFF)"
done < bookorbit-files.sha256.tsv
```

## 4. 证据边界（重要）

1. 本次**未启动 BookOrbit 实例**（未运行 Docker / Demo），所有行为结论来自源码阅读与静态推断。
2. 本次**未执行其测试套件**（未安装依赖）。仓库内 `*.test.ts` 只作为设计意图旁证，不作为“测试通过”的证据。
3. **GitHub API 被限流**（本机请求返回 HTTP 403 rate limit），star/fork/下载量等社交数据未取到权威数值，报告中不作事实结论。
4. 行号引用均基于上述固定 commit 的实际文件内容；文件若在该 commit 之后变动，行号会漂移，复核时请以 commit 为准。

## 5. 与报告章节的对应

| 证据文件 | 支撑报告章节 |
|---|---|
| `bookorbit-files.sha256.tsv` | §2 研究版本与方法、附录 A 取证表 |
| 报告内每条 `【源码事实】` 标注的路径与行号 | §4 八项分项调研 |
| 报告附录 B 固定 SHA 链接 | 全部结论的在线复核入口 |
