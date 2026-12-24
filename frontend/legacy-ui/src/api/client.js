export class ApiError extends Error {
  constructor(message, { code = 'error', status = 0, details = null } = {}) {
    super(message)
    this.name = 'ApiError'
    this.code = code
    this.status = status
    this.details = details
  }
}

function buildUrl(path, params) {
  if (!params) return path
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value === null || value === undefined || value === '') return
    query.append(key, String(value))
  })
  const text = query.toString()
  return text ? `${path}?${text}` : path
}

async function request(path, { method = 'GET', params = null, body = null, timeout = 45000 } = {}) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  let response
  try {
    response = await fetch(buildUrl(path, params), {
      method,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    })
  } catch (error) {
    clearTimeout(timer)
    if (error.name === 'AbortError') {
      throw new ApiError('请求超时，请稍后重试', { code: 'timeout' })
    }
    throw new ApiError('无法连接后端服务，请确认 python backend/run.py 已启动', {
      code: 'network_error',
    })
  }
  clearTimeout(timer)

  let payload = null
  try {
    payload = await response.json()
  } catch (error) {
    throw new ApiError('服务器返回了无法解析的响应', { status: response.status })
  }

  if (!response.ok || payload?.ok === false) {
    const info = payload?.error || {}
    throw new ApiError(info.message || `请求失败（HTTP ${response.status}）`, {
      code: info.code,
      status: response.status,
      details: info.details,
    })
  }
  return payload?.data
}

export const api = {
  get(path, params, timeout) {
    return request(path, { method: 'GET', params, timeout })
  },
  post(path, body, params, timeout) {
    return request(path, { method: 'POST', body, params, timeout })
  },
}
