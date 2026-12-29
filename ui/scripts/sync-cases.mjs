// 把 v5 交付包 06_配套文件 里的算例配置复制进前端（打包副本方案）。
//
// 用法（在 ui/ 目录）：
//   npm run sync:cases                 # 默认从 ../给C_接口包_v5_20261110gai00/06_配套文件 复制
//   npm run sync:cases -- <目录路径>    # B 交付了新包时，指定新包里的 06_配套文件
//
// 为什么需要：可视化要用站名、区间里程、运行时分、定员、交路周期、步长，
// 而后端没有任何接口返回这些数据。B 更新算例配置后重跑本脚本即可。
// 运行时前端会拿 /api/cases 的站数和总里程校验副本是否过期（见 src/stores/cases.ts）。
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const srcArg = process.argv[2]
const src = srcArg ? resolve(process.cwd(), srcArg) : resolve(here, '../../给C_接口包_v5_20261110gai00/06_配套文件')
const dest = resolve(here, '../src/data/cases')

if (!existsSync(src)) {
  console.error(`找不到来源目录：${src}\n请确认交付包的位置，或用参数指定 06_配套文件 的路径。`)
  process.exit(1)
}

mkdirSync(dest, { recursive: true })

const files = readdirSync(src).filter((f) => f.endsWith('.json'))
const manifest = { source: srcArg || '给C_接口包_v5_20261110gai00/06_配套文件', synced_at: new Date().toISOString(), files: {} }

for (const file of files) {
  const from = join(src, file)
  const to = join(dest, file)
  const raw = readFileSync(from)
  copyFileSync(from, to)
  const cfg = JSON.parse(raw.toString('utf-8'))
  manifest.files[file] = {
    case_id: cfg?.meta?.case_id ?? null,
    sha256: createHash('sha256').update(raw).digest('hex'),
  }
  console.log(`  ${file}  →  ${manifest.files[file].case_id}`)
}

writeFileSync(join(dest, '_manifest.json'), JSON.stringify(manifest, null, 2) + '\n', 'utf-8')
console.log(`共复制 ${files.length} 份配置到 src/data/cases/，清单 _manifest.json 已更新。`)
