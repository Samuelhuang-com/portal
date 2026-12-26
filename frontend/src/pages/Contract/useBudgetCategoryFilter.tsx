/**
 * 預算科目管理的篩選列：年度／部門／大項／狀態＋全文檢索
 * 資料已全部載入，篩選在前端完成。
 */
import { useMemo, useState } from 'react'
import { Button, Input, Select, Space } from 'antd'

import type { BudgetCategoryRecord } from '@/types/contract'

/** 部門可能是空字串（由合約反寫的科目），篩選時顯示為「（未分部門）」 */
const NO_DEPT = '（未分部門）'

interface Filters {
  year?: number
  dept?: string
  l1?: string
  enabled?: boolean
  keyword: string
}

const EMPTY: Filters = { keyword: '' }

export function useBudgetCategoryFilter(categories: BudgetCategoryRecord[]) {
  const [filters, setFilters] = useState<Filters>(EMPTY)
  const [page, setPage] = useState(1)

  const update = (patch: Partial<Filters>) => {
    setFilters(prev => ({ ...prev, ...patch }))
    setPage(1)
  }

  const options = useMemo(() => {
    const uniq = (values: string[]) =>
      [...new Set(values)]
        .sort((a, b) => a.localeCompare(b, 'zh-Hant'))
        .map(v => ({ value: v, label: v }))
    return {
      years: [...new Set(categories.map(c => c.budget_year))]
        .sort((a, b) => b - a)
        .map(y => ({ value: y, label: `${y} 年` })),
      depts: uniq(categories.map(c => c.dept || NO_DEPT)),
      l1s: uniq(categories.map(c => c.category_l1)),
    }
  }, [categories])

  // 全文檢索：空白分隔多個關鍵字，需全部符合；不分大小寫
  const filtered = useMemo(() => {
    const words = filters.keyword.toLowerCase().split(/\s+/).filter(Boolean)
    return categories.filter(c => {
      if (filters.year !== undefined && c.budget_year !== filters.year) return false
      if (filters.dept !== undefined && (c.dept || NO_DEPT) !== filters.dept) return false
      if (filters.l1 !== undefined && c.category_l1 !== filters.l1) return false
      if (filters.enabled !== undefined && c.is_enabled !== filters.enabled) return false
      if (words.length === 0) return true
      const text = [
        c.budget_year, c.dept, c.category_l1, c.category_l2,
        c.accounting_code, c.payment_code, c.maintain_unit,
      ].join(' ').toLowerCase()
      return words.every(w => text.includes(w))
    })
  }, [categories, filters])

  const active =
    filters.keyword.trim() !== '' ||
    [filters.year, filters.dept, filters.l1, filters.enabled].some(v => v !== undefined)

  const filterBar = (
    <Space wrap style={{ marginBottom: 16 }}>
      <Input.Search
        allowClear
        style={{ width: 280 }}
        placeholder="搜尋部門、大項、細項、科目代碼…"
        value={filters.keyword}
        onChange={e => update({ keyword: e.target.value })}
      />
      <Select
        allowClear
        style={{ width: 120 }}
        placeholder="預算年度"
        value={filters.year}
        onChange={v => update({ year: v })}
        options={options.years}
      />
      <Select
        allowClear
        showSearch
        style={{ width: 160 }}
        placeholder="部門"
        value={filters.dept}
        onChange={v => update({ dept: v })}
        options={options.depts}
      />
      <Select
        allowClear
        showSearch
        style={{ width: 180 }}
        placeholder="大項"
        value={filters.l1}
        onChange={v => update({ l1: v })}
        options={options.l1s}
      />
      <Select
        allowClear
        style={{ width: 100 }}
        placeholder="狀態"
        value={filters.enabled}
        onChange={v => update({ enabled: v })}
        options={[{ value: true, label: '啟用' }, { value: false, label: '停用' }]}
      />
      <Button disabled={!active} onClick={() => update({
        year: undefined, dept: undefined, l1: undefined, enabled: undefined, keyword: '',
      })}>
        清除條件
      </Button>
    </Space>
  )

  return { filtered, filterBar, active, page, setPage }
}
