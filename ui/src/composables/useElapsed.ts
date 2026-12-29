import { onUnmounted, ref } from 'vue'

/**
 * 长请求的等待计时：start() 从 0 开始走秒，stop() 停表。
 * 给 compare / sweep 这类同步接口的等待提示用，让用户知道后端还在算。
 */
export function useElapsed() {
  const seconds = ref(0)
  let timer: number | null = null

  function stop() {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }

  function start() {
    stop()
    seconds.value = 0
    const begin = Date.now()
    timer = window.setInterval(() => {
      seconds.value = Math.round((Date.now() - begin) / 1000)
    }, 500)
  }

  onUnmounted(stop)

  return { seconds, start, stop }
}
