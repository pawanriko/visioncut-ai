// On-device background removal using MediaPipe ImageSegmenter (selfie model).
// Runs entirely in the browser (WASM/GPU delegate) — no API key, no upload
// of the frame to any server. Best on people/portrait footage; generic
// subjects are better served by the remove.bg API button in the Media panel.

let segmenterPromise: Promise<any> | null = null

async function getSegmenter(): Promise<any> {
  if (!segmenterPromise) {
    segmenterPromise = (async () => {
      const { FilesetResolver, ImageSegmenter } = await import('@mediapipe/tasks-vision')
      const vision = await FilesetResolver.forVisionTasks(
        'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.4.0/wasm',
      )
      const modelAssetPath =
        'https://storage.googleapis.com/mediapipe-models/image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite'
      try {
        return await ImageSegmenter.createFromOptions(vision, {
          baseOptions: { modelAssetPath, delegate: 'GPU' },
          runningMode: 'IMAGE',
          outputConfidenceMasks: true,
          outputCategoryMask: false,
        })
      } catch {
        return ImageSegmenter.createFromOptions(vision, {
          baseOptions: { modelAssetPath, delegate: 'CPU' },
          runningMode: 'IMAGE',
          outputConfidenceMasks: true,
          outputCategoryMask: false,
        })
      }
    })()
    // Allow retry on next call if load fails (offline first attempt etc.)
    segmenterPromise.catch(() => { segmenterPromise = null })
  }
  return segmenterPromise
}

/**
 * Segment a still source (image element / video element current frame /
 * canvas) and return a transparent PNG blob with only the subject kept.
 */
export async function removeBgFromSource(source: any, width: number, height: number): Promise<Blob> {
  const seg = await getSegmenter()
  const result = seg.segment(source)
  const maskObj: any = result?.confidenceMasks?.[0] || result?.categoryMask || null
  if (!maskObj) throw new Error('Segmentation returned no mask for this frame.')
  // tasks-vision masks are Image wrappers — drawImage needs the real canvas
  // (exposed as .canvas in v1.4, or via getCanvas() in older versions).
  const mask = maskObj.canvas || (typeof maskObj.getCanvas === 'function' ? maskObj.getCanvas() : maskObj)
  const out = document.createElement('canvas')
  out.width = Math.max(2, Math.round(width))
  out.height = Math.max(2, Math.round(height))
  const ctx = out.getContext('2d')
  if (!ctx) throw new Error('Canvas unavailable for background removal.')
  ctx.drawImage(source, 0, 0, out.width, out.height)
  ctx.globalCompositeOperation = 'destination-in'
  ctx.drawImage(mask, 0, 0, out.width, out.height)
  ctx.globalCompositeOperation = 'source-over'
  return new Promise((resolve, reject) => {
    out.toBlob(b => (b ? resolve(b) : reject(new Error('Background removal produced no image.'))), 'image/png')
  })
}
