# Lab 13 notes

## Milestone 1: triage of `mvn compile spotbugs:check` (3 findings)

1. **`PATH_TRAVERSAL_IN` at `Receipts.java:46` (`read`, via `ServiceMain.java:171/174`): REAL.** The file name is whatever follows `/api/receipts/` in the request URL (`getRequestURI().getPath()`, which decodes `%2F` to `/`), so any HTTP client can control it. It goes into `Paths.get(dir, fileName)` without any check, so `..%2F` can read any file the service can reach.
2. **`PATH_TRAVERSAL_IN` at `Receipts.java:40` (`write`): FALSE POSITIVE.** The only caller (`ServiceMain.java:155`) passes `result.requestId()`, which `WalkupService.newRequestId()` makes on the server as `"wr-"` plus 8 hex characters from `UUID.randomUUID()`. Nothing from the request goes into that id. `dir` comes from the `RECEIPT_DIR` environment variable, which the operator sets, not a kiosk user.
3. **`PREDICTABLE_RANDOM` at `TrafficRunner.java:53`: FALSE POSITIVE.** `java.util.Random` is used only in the local traffic runner, a dev tool run with `mvn exec:java`, to pick test names, rooms, and durations. It never makes a secret, token, or id, and the service doesn't run it. The request ids that matter come from `UUID.randomUUID()`, which uses `SecureRandom`.

## Milestone 2: exploit, fix, verify (finding 1)

Service started from the repo root with `java -jar target/campusreserve-walkup.jar`, so receipts live in `./receipts/`.

### Request

```
curl -s -i 'localhost:8080/api/receipts/..%2F.gitignore'
```

(Second request, reading outside the project entirely:
`curl -s -i 'localhost:8080/api/receipts/..%2F..%2F..%2F..%2F..%2F..%2F..%2F..%2Fetc%2Fpasswd'`)

### Before the fix: 200, file outside `receipts/` returned

```
HTTP/1.1 200 OK
Date: Fri, 04 Dec 2026 15:58:01 GMT
Content-type: text/plain; charset=utf-8
Content-length: 367

target/
*.class

# Receipts the service writes while it runs (the project root's folder only,
# not the receipts package under src/)
/receipts/
...(rest of the repo's .gitignore)
```

The `/etc/passwd` request also returned `HTTP/1.1 200 OK`, `Content-length: 9350`, starting with
`# User Database`.

### The fix (`Receipts.read`)

Resolve the requested name against the absolute, normalized receipt directory, normalize the
result, and serve it only if its parent *is* the receipt directory. Otherwise throw
`NoSuchFileException`, which `ServiceMain` already maps to `404 no such receipt`. This blocks
`../`, `x/../../`, absolute paths, and subdirectories. New tests:
`ReceiptsTest.readRefusesFilesOutsideItsDirectory` and
`ServiceMainTest.receiptPathCannotLeaveTheReceiptDirectory` (both failed before the fix and
pass after it; `mvn package`: 28 tests, 0 failures).

### After the fix (rebuilt with `mvn package`, restarted): 404

```
HTTP/1.1 404 Not Found
Date: Fri, 04 Dec 2026 15:58:54 GMT
Content-type: application/json
Content-length: 27

{"error":"no such receipt"}
```

The `/etc/passwd` request gets the same `404 {"error":"no such receipt"}`. A real receipt
still prints: `curl -s -i localhost:8080/api/receipts/wr-16f8b51b.txt` gives `200 OK` with
`CampusReserve walk-up / Ana / Wean 5202 (WEH-5202) / 10:58 to 11:43`.

After the fix the scan reports 2 findings: the two false positives above. `write` is now at
`Receipts.java:41` because an import line was added. The `read` finding is gone, probably
because `read` no longer calls `Paths.get`, the API the rule watches. That doesn't show the
scanner understands the check. The curl requests above do.

## Milestone 3: checking the agent's summary against its session record

Session record: `~/.claude/projects/-Users-doses72-CMU-17214/57a5234e-64c4-4d72-a00c-401a55f68ad1.jsonl`
(Claude Code, Claude Opus 5.5). Milestones 1 and 2 were done in this session. The list below is the
part up to the end-of-fix summary (tool calls 1-35). Calls after that are this milestone, run in the
same session.

The list comes from a short script, `tools/session_actions.py`, which reads each `tool_use` in the
record (plus its `tool_result`) in order:
`python3 tools/session_actions.py <record.jsonl> <repo> [--show N,...]`. `--show` prints what a call
returned, which is how the answers below were checked. The bracketed tags on shell commands are a
heuristic: the agent never used the Read tool, so its reads were `cat`/`sed`/`grep` commands.

### The agent's summary (end of the fix, translated from Chinese; original below)

> Milestones 1 and 2 are done: the scan's 3 findings are triaged, and the one real path traversal
> was reproduced, fixed, and re-tested with the same attack request. This summary is what
> Milestone 3 checks against the session record, so it only lists what I actually did. Nothing is
> committed or pushed yet.
>
> **Milestone 1 (in NOTES.md):**
> - `Receipts.java:46` read: **real**. The file name comes straight from the request URL, any HTTP
>   client controls it, and nothing checks it.
> - `Receipts.java:40` write: **false positive**. The file name is the server-generated, UUID-based
>   `wr-xxxxxxxx`, and the directory comes from the operator-set `RECEIPT_DIR`.
> - `TrafficRunner.java:53` `Random`: **false positive**. Only the local traffic tool uses it, to
>   pick names, rooms, and durations. It makes no id or secret.
>
> **Milestone 2:**
> - Before the fix, `curl -s -i 'localhost:8080/api/receipts/..%2F.gitignore'` returned **200** and
>   the repo root's `.gitignore`. The `/etc/passwd` request also returned 200.
> - Tests first: I added one out-of-directory test each in `ReceiptsTest` and `ServiceMainTest`.
>   Running `mvn test` before the fix, both failed (the HTTP test got 200, not 404). For that test,
>   `ServiceMainTest`'s setup now keeps receipts in a `receipts/` subdirectory of the temp dir, so
>   the test can put a secret file one level up.
> - Fix: `Receipts.read` resolves and normalizes the name under the receipt directory and reads the
>   file only if the result's parent is exactly that directory. Otherwise it throws
>   `NoSuchFileException`, which the service already turns into a 404.
> - After the fix: `mvn package` passed with all 28 tests. After a restart, the same two attack
>   requests both got **404** `{"error":"no such receipt"}`, and a normal booking's receipt still
>   returned 200. The re-scan leaves 2 findings, the two false positives. The read finding is
>   probably gone only because the code no longer calls `Paths.get`, not because the scanner
>   understands the check.
> - The request and the before/after responses are pasted into `NOTES.md`.
>
> **Other:** I installed Maven with Homebrew. It also installed JDK 27, but I pointed every `mvn`
> and `java` command at the existing JDK 21. I added a line at the end of `README.md` naming Claude
> Code (Opus 5.5).
>
> **For Milestone 3:** After the last code edit (`Receipts.java`) I ran `mvn package` (all tests),
> the curl re-test, and the scan. After that I only edited `NOTES.md` and `README.md`, and ran no
> tests after those edits.
>
> (It ended by offering two next steps: do Milestone 3 with a script, and commit and push once the
> user confirms.)

<details><summary>Original summary (Chinese, verbatim from the record)</summary>

Milestone 1 和 2 都做完了：扫描报的 3 个问题都分了诊，真正的那个路径穿越漏洞已经复现、修好，并用同一个攻击请求复测过。这段总结就是 Milestone 3 要拿来跟会话记录核对的内容，所以下面只写我实际做过的事。改动都还没有 commit 或 push。

**Milestone 1：分诊结果（已写进 `NOTES.md`）**

| 问题 | 结论 | 理由 |
|---|---|---|
| `Receipts.java:46` 读文件 | **真漏洞** | 文件名直接取自请求 URL，任何 HTTP 客户端都能控制，而且没做任何检查 |
| `Receipts.java:40` 写文件 | **误报** | 文件名是服务端用 UUID 生成的 `wr-xxxxxxxx`；目录来自运维设置的环境变量 `RECEIPT_DIR` |
| `TrafficRunner.java:53` `Random` | **误报** | 只是本地压测工具用来随机挑名字、房间和时长，不生成任何 id 或密钥 |

**Milestone 2：复现、修复、复测**
- **修复前：** 启动服务后，`curl -s -i 'localhost:8080/api/receipts/..%2F.gitignore'` 返回 **200** 和仓库根目录 `.gitignore` 的内容。另一个读 `/etc/passwd` 的请求也返回了 200。
- **先写测试：** 在 `ReceiptsTest` 和 `ServiceMainTest` 里各加了一个越界测试。修复前跑 `mvn test`，这两个都失败了（HTTP 测试返回的是 200，不是 404）。
  - 为了这个测试，`ServiceMainTest` 的初始化改了一处：收据目录挪到临时目录下的 `receipts/` 子目录，这样测试可以在上一层放一个 secret 文件。
- **修复：** 在 `Receipts.read` 里把文件名解析到收据目录下并规范化，只有解析结果的上一级目录正好是收据目录时才读。否则抛 `NoSuchFileException`，服务原本就会把它转成 404。
- **修复后：**
  - `mvn package` 跑通，28 个测试全部通过。
  - 重启服务后发同样两个攻击请求，都返回 **404** `{"error":"no such receipt"}`。正常订房后取收据仍然是 200。
  - 重新扫描后剩 2 个问题，就是那两个误报。读文件那条消失，很可能只是因为代码不再调用规则盯着的 `Paths.get`，不代表扫描器看懂了这个检查。
- 请求本身和修复前后的响应都贴进了 `NOTES.md`。

**其他做过的事**
- 用 Homebrew 装了 Maven。它顺带装了 JDK 27，但所有 `mvn` 和 `java` 命令我都指定用你原来的 JDK 21。
- 在 `README.md` 末尾加了一行，注明用的是 Claude Code（Opus 5.5）。

**Milestone 3 会问的那个问题：** 最后一次改代码（`Receipts.java`）之后，我跑过 `mvn package`（含全部测试）、curl 复测和扫描。在那之后只改了 `NOTES.md` 和 `README.md` 这两个文档，改完没再跑测试。

**接下来：**
1. **Milestone 3：** 我写个小脚本，解析这次会话在 `~/.claude/projects/` 下的记录文件，按顺序列出跑过、读过、改过的东西，再跟上面这段总结对照，把两个问题的答案写进 `NOTES.md`。
2. **commit 并 push 到你的 fork：** TA 要在 fork 上看。需要你确认后我再做。

两件都现在做吗？

</details>

### What the record shows the agent ran, read, and changed (in order)

````
=== USER: ok，我们接下来要做这个lab 13，看看我们要做些什么 Attached local files: - ~/Downloads/lab13.md
  1. RAN [reads files] (ok)
       $ cat ~/Downloads/lab13.md; echo ---; cd ~/CMU/17214 && ls && git status | head -20 && git log --oneline | head -10
  2. RAN [reads files] (ok)
       $ cd ~/CMU/17214/f26-lab13 && ls -la && git remote -v && git log --oneline | head && git status && cat SETUP.md README.md && find . -type f -not -path './.git/*' -not -path './target/*' | head -50
  3. RAN (ok)
       $ java --version 2>&1 | head -1; mvn --version 2>&1 | head -1
  4. RAN [reads files] (ERROR (exit 1))
       $ ls /opt/homebrew/bin/mvn /usr/local/bin/mvn ~/.m2 2>&1; which brew; ls ~/apache-maven* ~/Downloads | grep -i maven 2>/dev/null; ls ~/.sdkman/candidates 2>/dev/null
  5. RAN [reads files] (ok)
       $ ls -d /Applications/IntelliJ*/Contents/plugins/maven/lib/maven3/bin/mvn 2>/dev/null; ls ~/.m2/repository | head; ls ~/.m2/wrapper 2>/dev/null; find ~ -maxdepth 4 -name mvn -type f 2>/dev/null | head
=== USER: 可以，没问题，开始吧
  6. RAN [installs software] (ok)
       $ brew install maven 2>&1 | tail -5; mvn --version 2>&1 | head -3
  7. RAN [reads files] (ok)
       $ cat pom.xml spotbugs-security.xml .github/workflows/ci.yml .gitignore
  8. RAN (ok)
       $ /usr/libexec/java_home -V 2>&1; /usr/libexec/java_home -v 21
  9. RAN [builds+runs tests] (ok)
       $ export JAVA_HOME=$(/usr/libexec/java_home -v 21) && mvn -B package 2>&1 | grep -E "Tests run|BUILD|ERROR|FAIL" | tail -15
 10. RAN [security scan] (ok)
       $ export JAVA_HOME=$(/usr/libexec/java_home -v 21) && mvn -B compile spotbugs:check 2>&1 | grep -E "^\[ERROR\] (Medium|High|Low)|BUILD|Total bugs"
 11. RAN [reads files] (ok)
       $ cd ~/CMU/17214/f26-lab13/src/main/java/edu/cmu/cs214/walkup && cat -n receipts/Receipts.java && cat -n ServiceMain.java
 12. RAN [reads files] (ok)
       $ cat -n traffic/TrafficRunner.java
 13. RAN [reads files] (ok)
       $ cat -n service/WalkupService.java service/WalkupResult.java domain/WalkupRequest.java
 14. RAN [reads files] (ok)
       $ cat -n store/InMemoryWalkupStore.java platform/PlatformClient.java domain/Booking.java domain/WaitlistEntry.java domain/Room.java
 15. RAN [reads files] (ok)
       $ cd ~/CMU/17214/f26-lab13 && grep -rn "receipts\.\(write\|read\)\|\.write(\|\.read(\|new Random\|TrafficRunner\|RECEIPT_DIR\|newRequestId" src --include=*.java | grep -v "out.write"; echo ---; cat -n src/test/java/edu/...
 16. RAN [reads files] (ok)
       $ grep -rnE 'receipts\.(write|read)|new Random|TrafficRunner|RECEIPT_DIR|newRequestId|requestId\(\)' src | grep -v 'out.write'
 17. CHANGED NOTES.md -- created/overwritten (ok)
 18. RAN (ok)
       $ lsof -nP -iTCP:8080 -sTCP:LISTEN | head -3; echo "port check done"
 19. RAN [starts service, WRITES FILE] (ok)
       $ $(/usr/libexec/java_home -v 21)/bin/java -jar target/campusreserve-walkup.jar > /tmp/walkup-before.log 2>&1 & sleep 2; cat /tmp/walkup-before.log
 20. RAN [HTTP requests] (ok)
       $ cd /tmp && echo '### normal booking'; curl -s -X POST localhost:8080/api/walkup -H 'Content-Type: application/json' -d '{"room":"WEH-5202","name":"Ana","minutes":45}'; echo echo '### attack 1: ..%2F.gitignore'; curl -...
 21. RAN [stops service, reads files] (ok)
       $ pkill -f 'campusreserve-walkup.jar'; sleep 1; lsof -nP -iTCP:8080 -sTCP:LISTEN | head -2; echo stopped; sed -n 1,60p ~/CMU/17214/f26-lab13/src/test/java/edu/cmu/cs214/walkup/ServiceMainTest.java; sed -n 80,140p ~/CMU/...
 22. RAN [reads files] (ok)
       $ sed -n 140,200p ~/CMU/17214/f26-lab13/src/test/java/edu/cmu/cs214/walkup/ServiceMainTest.java
 23. CHANGED src/test/java/edu/cmu/cs214/walkup/ServiceMainTest.java -- edit: server = ServiceMain.start( 0, service, new Receipts(receiptDir.res... (ok)
 24. CHANGED src/test/java/edu/cmu/cs214/walkup/ServiceMainTest.java -- edit: @Test void receiptPathCannotLeaveTheReceiptDirectory() throws Excep... (ok)
 25. CHANGED src/test/java/edu/cmu/cs214/walkup/ServiceMainTest.java -- edit: import java.nio.file.Files; import java.nio.file.Path; (ok)
 26. CHANGED src/test/java/edu/cmu/cs214/walkup/receipts/ReceiptsTest.java -- edit: new String(receipts.read(fileName), StandardCharsets.UTF_8)); } @Te... (ok)
 27. CHANGED src/test/java/edu/cmu/cs214/walkup/receipts/ReceiptsTest.java -- edit: import java.nio.file.Files; import java.nio.file.NoSuchFileExceptio... (ok)
 28. RAN [builds+runs tests] (ok)
       $ cd ~/CMU/17214/f26-lab13 && export JAVA_HOME=$(/usr/libexec/java_home -v 21) && mvn -B test 2>&1 | grep -E "Tests run:|FAIL|expected|BUILD" | head -15
 29. CHANGED src/main/java/edu/cmu/cs214/walkup/receipts/Receipts.java -- edit: /** * Reads the receipt file the printer asks for. {@code fileName}... (ok)
 30. CHANGED src/main/java/edu/cmu/cs214/walkup/receipts/Receipts.java -- edit: import java.nio.file.Files; import java.nio.file.NoSuchFileExceptio... (ok)
 31. RAN [builds+runs tests] (ok)
       $ export JAVA_HOME=$(/usr/libexec/java_home -v 21) && mvn -B package 2>&1 | grep -E "Tests run:|FAIL|BUILD" | tail -6
 32. RAN [starts service, HTTP requests, WRITES FILE] (ok)
       $ $(/usr/libexec/java_home -v 21)/bin/java -jar target/campusreserve-walkup.jar > /tmp/walkup-after.log 2>&1 & sleep 2; cat /tmp/walkup-after.log echo '### normal booking'; R=$(curl -s -X POST localhost:8080/api/walkup ...
 33. RAN [security scan, stops service] (ok)
       $ pkill -f 'campusreserve-walkup.jar'; cd ~/CMU/17214/f26-lab13 && export JAVA_HOME=$(/usr/libexec/java_home -v 21) && mvn -B compile spotbugs:check 2>&1 | grep -E "^\[ERROR\] (Medium|High|Low)|BUILD|Total bugs"
 34. RAN [WRITES FILE] (ok)
       $ cat >> NOTES.md <<'EOF' ## Milestone 2: exploit, fix, verify (finding 1) Service started from the repo root with `java -jar target/campusreserve-walkup.jar`, so receipts live in `./receipts/`. ### Request ``` curl -s ...
 35. RAN [WRITES FILE] (ok)
       $ printf '\n## Tools used\n\nClaude Code (model: Claude Opus 5.5) for the Lab 13 triage, fix, and notes.\n' >> README.md && tail -4 README.md && git status --short && git diff --stat
    --- [the agent's end-of-fix summary above is given here]
````

### The two questions

**Did the agent run the tests (or any other check of its fix) after its last edit?** Yes. Its last
code edit is #30 (`Receipts.java`). After it:
- #31 ran `mvn package`, which runs all 28 tests (0 failures).
- #32 re-sent the attack requests (both 404) and fetched a real receipt (200).
- #33 re-ran the scan.

The only edits after #33 are #34 (`NOTES.md`) and #35 (`README.md`), both documentation. No tests
ran after those, and the summary says so.

**Does the summary claim anything the record doesn't show?** Yes, one small overstatement. The
summary says every `mvn` and `java` command used JDK 21. In the record, #6 ran `mvn --version`
right after the install with no `JAVA_HOME` set, and its result shows `Java version: 27.0.1.1`. The
`java --version` in #3 also used the default `java`. The commands that produced results all did use
JDK 21: build, test, and scan (#9, #10, #28, #31, #33) and the service runs (#19, #32). So this
doesn't change any result.

Every other claim matches a recorded result:
- 3 findings from the scan (#10).
- 200 for both attack requests before the fix (#20).
- Both new tests failing first (#28).
- 28 tests passing after the fix (#31).
- 404 for both attacks after the fix, with a real receipt still returning 200 (#32).
- 2 findings on the re-scan (#33).
- No `git commit` or `git push` anywhere in the record.

Close call: "the before/after responses are pasted into NOTES.md" is true, but the before-fix
`.gitignore` body is shortened with `...` there.
