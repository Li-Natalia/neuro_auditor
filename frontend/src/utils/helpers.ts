const TIMEOUT_ERROR_MESSAGE =
  'Превышено время ожидания ответа от сервера. Попробуйте повторить запрос.'
const FORBIDDEN_ERROR_MESSAGE =
  'Недостаточно прав для выполнения запроса (403). Проверьте настройки доступа и ключи Yandex AI Studio.'
const UPSTREAM_ERROR_MESSAGE =
  'Ошибка AI-модели или сервис временно недоступен. Попробуйте позже.'

interface HttpErrorLike {
  code?: unknown
  message?: unknown
  response?: {
    status?: unknown
    data?: unknown
  }
}

function isObjectRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function isBlobValue(value: unknown): value is Blob {
  if (typeof Blob !== 'undefined' && value instanceof Blob) return true
  return isObjectRecord(value) && Object.prototype.toString.call(value) === '[object Blob]'
}

function extractDetailFromPayload(data: unknown): string | undefined {
  if (typeof data === 'string') {
    const trimmed = data.trim()
    if (!trimmed) return undefined
    if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
      try {
        return extractDetailFromPayload(JSON.parse(trimmed))
      } catch {
        return trimmed
      }
    }
    return trimmed.startsWith('<') ? undefined : trimmed
  }

  if (!isObjectRecord(data) || isBlobValue(data)) return undefined

  const { detail, message } = data
  if (typeof detail === 'string' && detail.trim()) {
    return detail.trim()
  }
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (isObjectRecord(item) && typeof item.msg === 'string' ? item.msg.trim() : ''))
      .filter(Boolean)
    if (messages.length > 0) return messages.join('; ')
  }
  if (typeof message === 'string' && message.trim()) {
    return message.trim()
  }
  return undefined
}

async function readBlobText(blob: Blob): Promise<string> {
  if (typeof blob.text === 'function') {
    return blob.text()
  }
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(typeof reader.result === 'string' ? reader.result : '')
    reader.onerror = () => reject(reader.error)
    reader.readAsText(blob)
  })
}

async function extractDetailFromBlob(blob: Blob): Promise<string | undefined> {
  try {
    const text = await readBlobText(blob)
    return extractDetailFromPayload(text)
  } catch {
    return undefined
  }
}

function resolveErrorMessage(
  err: unknown,
  backendDetail: string | undefined,
  fallback: string,
): string {
  const errObj: HttpErrorLike | undefined = isObjectRecord(err) ? (err as HttpErrorLike) : undefined
  const status = typeof errObj?.response?.status === 'number' ? errObj.response.status : undefined
  const code = typeof errObj?.code === 'string' ? errObj.code : undefined
  const rawMessage =
    typeof errObj?.message === 'string' && errObj.message.trim()
      ? errObj.message.trim()
      : err instanceof Error && err.message.trim()
        ? err.message.trim()
        : undefined

  const isTimeout =
    code === 'ECONNABORTED' ||
    code === 'ETIMEDOUT' ||
    (rawMessage !== undefined && /timeout/i.test(rawMessage)) ||
    status === 504

  if (isTimeout) {
    return backendDetail || TIMEOUT_ERROR_MESSAGE
  }
  if (status === 403) {
    return backendDetail || FORBIDDEN_ERROR_MESSAGE
  }
  if (status === 502 || status === 503) {
    return backendDetail || UPSTREAM_ERROR_MESSAGE
  }
  return backendDetail || rawMessage || fallback
}

/** Extracts a user-friendly error message synchronously (cannot read Blob response bodies). */
export function getErrorMessage(err: unknown, fallback = 'Произошла ошибка'): string {
  const errObj = isObjectRecord(err) ? (err as HttpErrorLike) : undefined
  const backendDetail = extractDetailFromPayload(errObj?.response?.data)
  return resolveErrorMessage(err, backendDetail, fallback)
}

/** Extracts a user-friendly error message asynchronously, including JSON details inside Blob errors. */
export async function extractErrorMessage(
  err: unknown,
  fallback = 'Произошла ошибка',
): Promise<string> {
  const errObj = isObjectRecord(err) ? (err as HttpErrorLike) : undefined
  const data = errObj?.response?.data
  const backendDetail = isBlobValue(data)
    ? await extractDetailFromBlob(data)
    : extractDetailFromPayload(data)
  return resolveErrorMessage(err, backendDetail, fallback)
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

export function classNames(...parts: Array<string | false | undefined | null>): string {
  return parts.filter(Boolean).join(' ')
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}
