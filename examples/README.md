# examples

示例用的都是**公有领域**作品或本仓库生成的数据，可以随仓库分发。

| 文件 | 来源 | 说明 |
|---|---|---|
| `pride-and-prejudice.txt` | [Project Gutenberg #1342](https://www.gutenberg.org/ebooks/1342) | Jane Austen，1813 年出版，公有领域 |
| `build-0.212/` | 由上面的文本生成 | 6 页码页（PNG + PDF）+ `backup-info.json` |

生成方式：

```bash
python pbv1_cli.py encode examples/pride-and-prejudice.txt \
    --module 0.212 --parity 21 --title "Pride and Prejudice (1813)" \
    -o examples/build-0.212
```

该样本的关键数字与验证记录见 [../docs/MEASUREMENTS.md](../docs/MEASUREMENTS.md) 第 1 节。

## 码页预览

`build-0.212/` 同时保留了逐页 PNG 与合并后的 PDF：

- **PNG**（`datapage-01.png` … `datapage-06.png`）是**给你看的**：不装任何依赖就能在 GitHub
  上直接看清一份备份长什么样、密度如何、说明文字怎么排；
- **PDF**（`datapages.pdf`）是**拿去打印的**：600dpi、16 开、页面尺寸精确，
  打印时选「实际大小 / 100%」。

两者内容等价，PNG 的像素尺寸与 PDF 页面一致。

## 解码示例

示例目录可直接解码，不需要先导出图片：

```bash
# 从 PDF 逐页渲染后读码（自动逐页处理）
python pbv1_cli.py decode examples/build-0.212 --expect examples/pride-and-prejudice.txt

# 也可以只给单张 PNG
python pbv1_cli.py decode examples/build-0.212/datapage-01.png -o one-page.bin
```

注意：只给单张图时，读到的码块数不足 `k`，会明确报「码块不足」而不是给出错误结果。

