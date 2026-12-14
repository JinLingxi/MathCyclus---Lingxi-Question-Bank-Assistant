# 维护脚本目录

> 2026-12-12 已复核脚本清单。下方 A 节起保留 2026-09-24 的分组说明，当前脚本以实际源码为准。
> 不确定的脚本保留，不因为“没有被主程序 import”就删除；很多脚本是人工维护、迁移或发布入口。

## 2026-12-12 本机索引

本机完整清单位于 `reports/maintenance_20261212_01/scripts.csv`。共 680 个脚本，其中 Python 661 个、Node.js 18 个、PowerShell 1 个。索引按脚本相对路径逐项记录管理状态、用途、执行前检查、操作线索、可见参数、主入口保护和静态引用数。清单保存在本地报告目录，随项目更新需重新盘点。

| 用途分类 | 数量 | 使用前先确认 |
|---|---:|---|
| 录题与导出 | 216 | 输入批次、目标库、输出文件是否已存在 |
| 历史任务辅助 | 194 | 原任务是否已结案、相对路径及依赖是否仍适用 |
| 数据维护 | 107 | 写入范围、预演差异、备份及恢复方式 |
| 检查与报告 | 91 | 是否另写报告、读取的库和比较基线 |
| 回归测试 | 60 | 隔离目录、测试库、浏览器端口及是否会执行迁移 |
| 备份与环境 | 9 | 可用空间、包范围、目标版本及覆盖方式 |
| 试验与预览 | 3 | 试验库位置、预览输出和正式库边界 |

建议先按“管理状态”筛选。457 个本地任务脚本由 Git 忽略，97 个已跟踪，126 个待纳管。待纳管的文件在加入版本库前应检查有无个人路径、历史题源和批次专用数据。脚本未被静态引用时，也可能仍由人工或外部任务调用。

本次通过语法树和文本线索分类，未导入被扫描的脚本。299 个 Python 文件未识别到主入口保护，84 个脚本出现 SQL 写入线索，48 个出现删除或移动线索。几组可能重叠。测试库写入也会命中，动态调用则可能漏检。Node.js 和 PowerShell 只做文本分类，引用数和主入口检查不适用。

## 使用规则

1. 先确认目标数据库、输出目录和备份位置，再运行脚本。
2. 先静态查看入口和调用链。部分历史脚本会在加载时执行顶层语句，直接运行 `--help` 也可能触发写入。
3. 冒烟测试在独立副本运行，操作方法见[题库回归验收清单](题库回归验收清单.md)。
4. 对名称含 `dry_run` 的脚本，核对实际写入目标和默认参数，确认预览结果后再进入正式写入。
5. `apply_*.py`、`merge_*.py`、`delete_*.py`、`split_*.py`、`normalize_*.py` 和 `sync_*.py` 可能改变数据或旧 TeX，运行前必须备份并保留审计报告。

## A. 长期维护与发布入口

这些脚本属于当前项目的持续维护接口，应随源码保留：

`backup_database.py`、`browse_question_db.py`、`build_combined_preview_db.py`、
`build_source_release_package.py`、`check_project_hygiene.py`、
`create_pdf_import_job.py`、`diff_preview_databases.py`、`export_db_to_tex.py`、
`export_relation_summary.py`、`init_local_workspace.py`、`local_data_bundle.py`、
`migrate_schema.py`、`precommit_database_audit.py`、
`promote_preview_to_database.py`、`rebuild_preview_pipeline.py`、
`scan_tex_library.py`、`update_local_installation.py`。

其中 `promote_preview_to_database.py` 虽然是长期入口，但属于正式写库操作，不能当作普通检查脚本运行。

## B. 只读审计脚本

以下脚本用于发现问题、输出报告或检查 Git/数据边界，默认不应修改正式题库：

- `audit_*.py`
- `check_project_hygiene.py`
- `diff_preview_databases.py`
- `review_equivalence_decisions.py`
- `review_paper_mapping.py`
- `generate_data_warning_review_pack.py`
- `generate_equivalence_review_pack.py`
- `generate_paper_name_mapping.py`
- `export_relation_summary.py`

审计报告通常写入 `reports/`，该目录属于本地生成物，不应提交到 Git。

## C. Smoke 与发布回归脚本


Smoke 脚本的判断原则是：优先使用临时目录或临时数据库，检查正式数据库内容不变；如果某个 smoke 需要真实数据，应在脚本说明中明确写出。

## D. 预览、迁移和人工确认脚本

这些脚本不是废弃代码，但不应加入普通启动流程：

- `*_dry_run.py`，以及 `commit_import_drafts_dry_run.py`、`migrate_assets_dry_run.py`、`migrate_tex_to_db_dry_run.py`：生成迁移或导入预览。
- `import_book_json_dry_run.py`、`import_draft_json_dry_run.py`、`import_topic_json_dry_run.py`：检查结构化数据导入内容。
- `apply_data_warning_review_dry_run.py`、`apply_equivalence_review_dry_run.py`、`apply_paper_name_mapping_dry_run.py`、`apply_paper_question_corrections_dry_run.py`：根据人工确认清单生成下一步动作预览。

这类脚本的正确顺序是“备份 → dry-run/报告 → 人工确认 → 写入脚本 → 再审计”，不能直接批量执行。

## E. 已发生数据整理的手工脚本

以下脚本可能是某轮数据清洗留下的人工维护入口，暂时保留，但不应重复运行：

`apply_confirmed_asset_references.py`、`apply_confirmed_cleanup_decisions.py`、
`apply_confirmed_track_corrections.py`、`apply_explicit_paper_naming_decisions.py`、
`apply_g_paper_review.py`、`apply_tex_metadata_sync.py`、
`delete_questions_with_backup.py`、`mark_confirmed_question_variant.py`、
`merge_confirmed_questions.py`、`normalize_question_choices_json.py`、
`remove_redundant_tikz_asset_reference.py`、`split_shared_track_questions.py`、
`split_track_review_papers.py`、`sync_legacy_source_from_paper_relation.py`。

这些脚本的存在不代表仍有待执行任务。是否再次运行必须以新的审计报告和人工决策为准；尤其是删除、合并、拆分和旧 TeX 同步操作，不能因为脚本仍在目录中就重复执行。

## 后续维护约定

- 新增长期入口时，同时在本文档补充职责和是否写库。
- 新增一次性数据脚本时，文件名优先包含 `dry_run` 或 `review`，并在脚本帮助中写明输入、输出和回滚方式。
- 脚本失去用途时先标记为历史脚本并保留一个版本周期，确认没有回滚或审计价值后再删除。
