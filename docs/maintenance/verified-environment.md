# 独立 Python 环境与复现

## 已验证组合

2026-09-11 使用 MOA_test 的 Python 3.10.12 创建**不继承 system-site-packages** 的 venv：
`temporary_script/validation/clean_py310_20260911/`。
安装本项目 editable 及 `web,test,legacy-rag` extras；`pip check` 返回 `No broken requirements found.`。
验证时使用 `run_offline.py --no-supplements`，不追加此前的 pytest/PDF/statsmodels 补充目录。
没有修改共享 MOA_test；其原有 8 项冲突仍留在原环境，不是这个独立环境的依赖。

安装先将现有 pip 缓存以软链接整理为 wheelhouse，未重复复制缓存的大包。
只对缺少的包进行两批限时下载（120 秒、300 秒），均零重试；之后的解析和安装使用 `--no-index`。
未安装 PyTorch/open_clip：图片路径收集不需要它们，向量生成的重依赖现在只在显式执行时导入。
未执行 CLIP 模型下载、索引重建或真实模型 API。

## 复现命令

以下命令应在项目根目录使用**新的环境目录**执行，不要覆盖当前工作环境：

```bash
/home/luxiang/anaconda/envs/MOA_test/bin/python -m venv /path/to/new-env
/path/to/new-env/bin/python -m pip install --retries 0 --timeout 20 \
  setuptools==82.0.1 wheel==0.45.1
/path/to/new-env/bin/python -m pip install --retries 0 --timeout 20 \
  --no-build-isolation -c scripts/setup/constraints-py310-20260911.txt \
  -e '.[web,test,legacy-rag]'
/path/to/new-env/bin/python -m pip check
```

本机离线复现可在 pip install 命令中加入
`--no-index --find-links temporary_script/validation/wheelhouse_py310_20260911`。
wheelhouse 中多数文件链接到本机 pip 缓存，并非可搬走的独立发布包；清理缓存后离线安装可能失效。

版本约束记录本次安装得到的 167 个分发包（含构建/检查工具），实际依赖仍以 pyproject.toml 为准。
约束文件不是 requirements 文件，不会主动安装全部条目，也不包含 R、外部二进制或模型权重。
固定版本只证明本次 Python 3.10/Linux 验证组合，不承诺其他 Python/平台兼容或安全审计结论。

## 使用与验证

```bash
PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
  temporary_script/validation/clean_py310_20260911/bin/python \
  temporary_script/validation/run_offline.py --no-supplements -m 'not integration'
temporary_script/validation/clean_py310_20260911/bin/python \
  temporary_script/organization/verify_web_http.py
```

R 验证使用原 MOA_test 中已有的 Rscript/R 库，不声称已给 Python venv 安装独立 R 环境：

```bash
PYTHONDONTWRITEBYTECODE=1 /home/luxiang/anaconda/envs/MOA_test/bin/python \
  temporary_script/validation/run_offline.py --synthetic-r
```

该模式只运行固定的 5 项合成缺失值填补测试，只放行当前环境的 Rscript 和本轮生成的 `.R` 脚本；
禁用用户 R 启动文件，不改 R 包、不下载模型。Python 审计钩子不是对子进程的操作系统级沙箱。
测试结果和剩余业务验收边界见 [验证记录](../testing/README.md)。
