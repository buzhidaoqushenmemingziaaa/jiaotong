import * as echarts from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TitleComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { onUnmounted } from 'vue'
import type { EChartsCoreOption } from 'echarts/core'

echarts.use([BarChart, LineChart, GridComponent, LegendComponent, TitleComponent, TooltipComponent, CanvasRenderer])

/**
 * 单个 ECharts 实例的最小封装：给容器和配置就渲染，组件卸载时销毁并移除 resize 监听。
 * 对比页、敏感性页这种「一张图」的页面用它；多图联动的可视化页自己管实例。
 */
export function useEChart() {
  let chart: echarts.ECharts | null = null

  function onResize() {
    chart?.resize()
  }

  /** 每次都整体替换配置（notMerge），避免上一次的 series 残留 */
  function render(el: HTMLElement | undefined, option: EChartsCoreOption) {
    if (!el) return
    if (!chart || chart.isDisposed()) {
      chart = echarts.init(el)
      window.addEventListener('resize', onResize)
    }
    chart.resize()
    chart.setOption(option, true)
  }

  onUnmounted(() => {
    window.removeEventListener('resize', onResize)
    chart?.dispose()
    chart = null
  })

  return { render }
}
