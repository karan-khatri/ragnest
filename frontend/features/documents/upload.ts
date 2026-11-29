// Matches the backend's default PDF_MAX_UPLOAD_MB (src/app/core/config.py).
export const MAX_UPLOAD_SIZE_MB = 50
export const MAX_UPLOAD_SIZE_BYTES = MAX_UPLOAD_SIZE_MB * 1024 * 1024

export function validatePdfFile(file: File): string | null {
  const isPdf = file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf")
  if (!isPdf) return "Only PDF files are supported."
  if (file.size > MAX_UPLOAD_SIZE_BYTES) return `File exceeds the ${MAX_UPLOAD_SIZE_MB}MB limit.`
  if (file.size === 0) return "File is empty."
  return null
}

export function isZipFile(file: File): boolean {
  return file.name.toLowerCase().endsWith(".zip")
}

/** The parsed output of a Docling document. Same size limit as the PDF - the
 * backend presigns both with PDF_MAX_UPLOAD_MB. */
export function validateParsedZip(file: File): string | null {
  if (!isZipFile(file)) return "Only ZIP files are supported."
  if (file.size > MAX_UPLOAD_SIZE_BYTES) return `File exceeds the ${MAX_UPLOAD_SIZE_MB}MB limit.`
  if (file.size === 0) return "File is empty."
  return null
}

/**
 * Uploads a file directly to S3 using a presigned POST. Uses XMLHttpRequest
 * (not fetch) because it's the only browser API that reports upload progress.
 */
export function uploadFileToS3(
  uploadUrl: string,
  uploadFields: Record<string, string>,
  file: File,
  onProgress?: (percent: number) => void,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const formData = new FormData()
    for (const [key, value] of Object.entries(uploadFields)) {
      formData.append(key, value)
    }
    // "file" must be appended last - S3 rejects the upload otherwise, since
    // it requires the file field to follow the policy fields in the body.
    formData.append("file", file)

    const xhr = new XMLHttpRequest()
    xhr.open("POST", uploadUrl)

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && onProgress) {
        onProgress(Math.round((event.loaded / event.total) * 100))
      }
    }

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve()
      } else {
        reject(new Error(`Upload failed (${xhr.status})`))
      }
    }
    xhr.onerror = () => reject(new Error("Upload failed - check your connection"))

    xhr.send(formData)
  })
}
