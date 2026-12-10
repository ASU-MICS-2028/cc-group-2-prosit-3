/*
 * Navigation helpers: a Back that returns to the page you came from inside the app (like the
 * browser's back button), and falls back to a sensible page when you arrived on this one directly.
 */
import { ref } from 'vue'
import { HOME, session } from '../stores/session'

const stack: string[] = [location.hash || '#/']
/** How many pages back inside the app (reactive, so Back buttons can update their label). */
export const depth = ref(0)

window.addEventListener('hashchange', () => {
  const h = location.hash || '#/'
  if (stack.length > 1 && stack[stack.length - 2] === h) stack.pop() // went back
  else if (stack[stack.length - 1] !== h) stack.push(h)
  depth.value = stack.length - 1
})

/** Where "home" is for whoever is looking: their own dashboard, or sign-in for visitors. */
export const homeHref = () => (session.user ? HOME[session.user.role] : '#/login')
export const homeLabel = () => (session.user ? 'My dashboard' : 'Staff sign in')

export function goBack(fallback = homeHref()) {
  if (depth.value > 0) history.back()
  else location.hash = fallback
}
