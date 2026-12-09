# examples

示例用的都是**公有领域**作品或本仓库生成的数据，可以随仓库分发。

| 文件 | 来源 | 说明 |
|---|---|---|
| `pride-and-prejudice.txt` | [Project Gutenberg #1342](https://www.gutenberg.org/ebooks/1342) | Jane Austen，1813 年出版，公有领域 |
| `build-0.212/` | 由上面的文本生成 | 6 页码页 + `datapages.pdf` + `backup-info.json` |

生成方式：

```bash
python pbv1_cli.py encode examples/pride-and-prejudice.txt \
    --module 0.212 --parity 21 --title "Pride and Prejudice (1813)" \
    -o examples/build-0.212
```

该样本的关键数字与验证记录见 [../docs/MEASUREMENTS.md](../docs/MEASUREMENTS.md) 第 1 节。

> 注意：`datapages.pdf` 是为验证而生成的完整产物，约 2 MB。
> 如果仓库体积敏感，可以只保留源码与说明，让使用者自行生成。
