// On-device background removal using MediaPipe ImageSegmenter (DeepLab
// general object segmentation). Runs entirely in the browser (WASM/GPU
// delegate) — no API key, no upload of the frame to any server. The selfie
// (people-only) model is available via the remove.bg API button for generic
// subjects in the Media panel if needed.

let segmenterPromise: Promise<any> | null = null

async function getSegmenter(): Promise<any> {
  if (!segmenterPromise) {
    segmenterPromise = (async () => {
      const { FilesetResolver, ImageSegmenter } = await import('@mediapipe/tasks-vision')
      const vision = await FilesetResolver.forVisionTasks(
        'https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.4.0/wasm',
      )
      const modelAssetPath =
        'https://storage.googleapis.com/mediapipe-models/image_segmenter/deeplab_v3/float32/latest/deeplab_v3.tflite'
      const opts = (delegate: 'GPU' | 'CPU') => ({
        baseOptions: { modelAssetPath, delegate },
        runningMode: 'IMAGE' as const,
        outputConfidenceMasks: false,
        outputCategoryMask: true,
      })
      try {
        return await ImageSegmenter.createFromOptions(vision, opts('GPU'))
      } catch {
        return ImageSegmenter.createFromOptions(vision, opts('CPU'))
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
  const maskObj: any = result?.categoryMask || result?.confidenceMasks?.[0] || null
  if (!maskObj) throw new Error('Segmentation returned no mask for this frame.')
  // tasks-vision masks are Image wrappers — drawImage needs the real canvas
  // (exposed as .canvas in v1.4, or via getCanvas() in older versions).
  let mask: any = maskObj.canvas || (typeof maskObj.getCanvas === 'function' ? maskObj.getCanvas() : maskObj)
  // DeepLab category mask encodes class ids (0 = background) in grayscale:
  // convert to an alpha mask (foreground classes opaque, background clear).
  if (mask && typeof mask.getContext === 'function') {
    const mw = mask.width, mh = mask.height
    const mc = document.createElement('canvas'); mc.width = mw; mc.height = mh
    const mctx = mc.getContext('2d', { willReadFrequently: true })
    if (mctx) {
      mctx.drawImage(mask, 0, 0)
      const id = mctx.getImageData(0, 0, mw, mh)
      const px = id.data
      for (let i = 0; i < px.length; i += 4) {
        const fg = px[i] > 0
        px[i] = 255; px[i + 1] = 255; px[i + 2] = 255; px[i + 3] = fg ? 255 : 0
      }
      mctx.putImageData(id, 0, 0)
      mask = mc
    }
  }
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
