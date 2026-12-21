---
paths:
  - "**/*.py"
---

# Python 规约（PEP 8 + 类型/并发/异常/日志）

命名以 PEP 8 为准（snake_case，非其余语言常见的 camelCase）；通用条目见 core.md。

## 命名与常量

1. 【强制】模块/包/函数/变量 `snake_case`，类 `PascalCase`，常量 `UPPER_SNAKE`；私有约定单下划线前缀，不用 `__name__` 风格自造 dunder。
2. 【强制】禁止魔法值：提取为模块级常量或 `enum.Enum`/`StrEnum`；固定取值范围一律用枚举。
3. 【强制】布尔判断函数命名 `is_xxx`/`has_xxx`（Python 无 Java 序列化陷阱，允许 is 前缀）。

## 类型与 OOP

1. 【强制】公开函数必须带类型注解与 docstring（功能、参数、返回、可能抛出的异常）；`Optional[X]`/`X | None` 显式声明可空，调用方判 None。
2. 【强制】浮点数判等禁 `==`：用 `math.isclose()`；金额用 `decimal.Decimal`（字符串构造），禁 float 存钱。
3. 【强制】禁止可变默认参数 `def f(x, items=[])`——用 `None` 哨兵 + 函数体内初始化。
4. 【强制】`__init__` 内禁止重业务逻辑（网络/DB 调用），拆到工厂方法或 `init()`；数据类用 `@dataclass`/pydantic，等价于 POJO 规约。
5. 【强制】比较用 `==`（值）与 `is`（仅 None/单例），禁止 `is` 比较字符串或数字。
6. 【推荐】f-string 优先；循环内大量拼接用 `''.join(parts)`；能不可变则不可变（tuple/frozenset、dataclass frozen=True）。

## 集合

1. 【强制】禁止在迭代中增删原容器——迭代副本（`for k in list(d)`）或推导式重建。
2. 【强制】自定义对象入 set/作 dict key 必须同时实现 `__eq__` 与 `__hash__`。
3. 【推荐】遍历 KV 用 `dict.items()`（对应 entrySet）；去重用 set 而非 `x in list` 循环；已知规模的容器一次性构造而非逐个 append。

## 并发

1. 【强制】线程/进程一律经池管理，显式设置 `max_workers`，禁止裸 `threading.Thread` 散养与无界提交；`ThreadPoolExecutor` 同时设置 `thread_name_prefix` 便于排错（`ProcessPoolExecutor` 无此参数，勿传）。
2. 【强制】锁必须用 `with lock:` 上下文管理；多把锁全局固定加锁顺序防死锁。
3. 【强制】asyncio 中禁止调用阻塞 IO（requests、time.sleep）——用异步库或 `run_in_executor`。
4. 【推荐】`contextvars` 对应 ThreadLocal，任务结束清理；共享可变状态一律显式加锁或用原子结构，不把"GIL 恰好没切换"当线程安全——普通 CPython 下多数复合操作（`d[k] += 1` 等）本就非原子，free-threaded 构建（3.13+ 可选构建，非默认）下更无 GIL 兜底。

## 异常与日志

1. 【强制】禁止裸 `except:` 与 `except Exception: pass`；catch 尽量具体；不吞异常，要么处理要么 `raise ... from e` 保留因果链。
2. 【强制】禁止用异常做流程控制（StopIteration 等语言机制除外）。预检 vs 捕获按状态归属选择：**进程内自有状态**（参数判 None、dict 键已知范围）用预检；**外部/共享状态**（文件存在性、网络资源、并发字典）遵循 Python 惯用 EAFP——先检查后使用存在 TOCTOU 竞态，应直接操作并捕获**具体**预期异常（`FileNotFoundError`，而非宽泛 Exception）。
3. 【强制】资源一律 `with`（文件、连接、锁）；finally 中禁止 return。
4. 【强制】自定义业务异常层次（`ServiceError`/`DAOError`），不直接 `raise Exception("...")`。
5. 【强制】用 `logging`（或 loguru/structlog），业务代码禁 `print`；懒格式化 `logger.debug("id: %s", x)`，禁止 f-string 进日志参数位；记异常用 `logger.exception(...)` 自动带堆栈。
6. 【推荐】日志分级同 Java 条：生产禁 DEBUG，WARN 记无效参数，ERROR 只记系统错误。

## 数据库

1. 【强制】SQL 参数化：`cursor.execute("... WHERE id=%s", (uid,))`，禁止 f-string/`%`/`.format` 拼 SQL。
2. 【强制】ORM（SQLAlchemy 等）查询指定列或映射到模型，遵循 mysql.md 全部规则；更新同时更新 `gmt_modified`。

## 工程

1. 【强制】依赖锁定（uv.lock / poetry.lock / requirements.txt 带版本）；生产禁止依赖未锁定版本。
2. 【推荐】格式化与静态检查：ruff（format + lint）+ mypy/pyright；行宽建议 120 或项目统一 88，二选一写进 pyproject。
3. 【推荐】接口层（FastAPI 等）：入参用 pydantic 校验（长度/范围/分页上限），错误响应统一错误码结构。
