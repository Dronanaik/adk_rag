import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  ChevronUp,
  Copy,
  Check,
  Eye,
  FileText,
  Layers,
  Loader2,
  Sparkles,
} from 'lucide-react'
import { fetchExtractionPageBlob } from '../api'
import styles from './ExtractionShowcase.module.css'

const KIND_STYLE = {
  text: { stroke: '#22d3ee', fill: 'rgba(34, 211, 238, 0.14)', label: 'Text' },
  table: { stroke: '#a78bfa', fill: 'rgba(167, 139, 250, 0.18)', label: 'Table' },
  image: { stroke: '#fbbf24', fill: 'rgba(251, 191, 36, 0.20)', label: 'Figure' },
}

function renderHighlightedText(fullText, needle) {
  if (!fullText) return 'Extracting text from this page…'
  const cleanNeedle = (needle || '').trim().slice(0, 60)
  if (!cleanNeedle || cleanNeedle.startsWith('[')) return fullText

  const idx = fullText.toLowerCase().indexOf(cleanNeedle.toLowerCase())
  if (idx === -1) return fullText

  return (
    <>
      {fullText.slice(0, idx)}
      <mark className={styles.highlightMark}>
        {fullText.slice(idx, idx + cleanNeedle.length)}
      </mark>
      {fullText.slice(idx + cleanNeedle.length)}
    </>
  )
}

export default function ExtractionShowcase({ extractionPreview, isUploading }) {
  const pages = extractionPreview?.pages || []
  const documentId = extractionPreview?.document_id || ''
  const filename = extractionPreview?.filename || ''
  const totalPages = extractionPreview?.total_pages || pages.length
  const activePageFromServer = extractionPreview?.active_page || 1

  const [selectedPageNum, setSelectedPageNum] = useState(1)
  const [autoFollow, setAutoFollow] = useState(true)
  const [collapsed, setCollapsed] = useState(false)
  const [selectedBlockId, setSelectedBlockId] = useState(null)
  const [copied, setCopied] = useState(false)
  const [imageUrls, setImageUrls] = useState({})
  const [imageLoading, setImageLoading] = useState(false)

  const urlCacheRef = useRef({})
  const lastDocIdRef = useRef('')

  // Reset cache when a new document starts extracting
  useEffect(() => {
    if (documentId && documentId !== lastDocIdRef.current) {
      Object.values(urlCacheRef.current).forEach((url) => URL.revokeObjectURL(url))
      urlCacheRef.current = {}
      setImageUrls({})
      lastDocIdRef.current = documentId
      setSelectedPageNum(1)
      setSelectedBlockId(null)
      setAutoFollow(true)
      setCollapsed(false)
    }
  }, [documentId])

  // Revoke object URLs on unmount
  useEffect(() => {
    return () => {
      Object.values(urlCacheRef.current).forEach((url) => URL.revokeObjectURL(url))
      urlCacheRef.current = {}
    }
  }, [])

  // Auto-follow active page while extracting
  useEffect(() => {
    if (autoFollow && activePageFromServer) {
      setSelectedPageNum(activePageFromServer)
      setSelectedBlockId(null)
    }
  }, [autoFollow, activePageFromServer])

  const currentPage = useMemo(() => {
    if (!pages.length) return null
    return pages.find((p) => p.page_num === selectedPageNum) || pages[0]
  }, [pages, selectedPageNum])

  const currentPageNum = currentPage?.page_num || 1
  const pageImageCacheKey = `${documentId}:${currentPageNum}`
  const currentImageUrl = imageUrls[pageImageCacheKey]

  // Fetch authenticated PNG for PDF pages when selected
  useEffect(() => {
    if (!documentId || !currentPage?.has_image) return
    if (urlCacheRef.current[pageImageCacheKey]) return

    let cancelled = false
    setImageLoading(true)
    fetchExtractionPageBlob(documentId, currentPageNum)
      .then((blobUrl) => {
        if (cancelled) {
          URL.revokeObjectURL(blobUrl)
          return
        }
        urlCacheRef.current[pageImageCacheKey] = blobUrl
        setImageUrls((prev) => ({ ...prev, [pageImageCacheKey]: blobUrl }))
      })
      .catch(() => {
        // Ignore transient preview errors while page is still rendering
      })
      .finally(() => {
        if (!cancelled) setImageLoading(false)
      })

    return () => {
      cancelled = true
    }
  }, [documentId, currentPage?.has_image, currentPageNum, pageImageCacheKey])

  if (!pages.length) {
    return null
  }

  const blocks = currentPage?.blocks || []
  const selectedBlock = blocks.find((b) => b.id === selectedBlockId) || null
  const isExtracting =
    isUploading && pages.some((p) => p.status === 'extracting')

  function goToPage(nextNum) {
    setAutoFollow(false)
    setSelectedBlockId(null)
    setSelectedPageNum(Math.max(1, Math.min(totalPages || pages.length, nextNum)))
  }

  async function handleCopy() {
    if (!currentPage?.extracted_markdown) return
    try {
      await navigator.clipboard.writeText(currentPage.extracted_markdown)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      // Ignore clipboard permission errors
    }
  }

  return (
    <div className={`glass-card ${styles.showcaseCard}`}>
      <div className={styles.toolbar}>
        <div className={styles.titleGroup}>
          <span className={styles.titleIcon}>
            <Layers size={17} />
          </span>
          <div>
            <h3 className={styles.heading}>Dual-Pane Live Extraction</h3>
            <div className={styles.filename} title={filename}>
              {filename}
            </div>
          </div>
          {isExtracting ? (
            <span className={styles.livePill}>
              <span className={styles.pulseDot} />
              Extracting Page {activePageFromServer} of {totalPages}
            </span>
          ) : (
            <span className={styles.donePill}>
              <Sparkles size={13} />
              Extraction Complete ({totalPages} {totalPages === 1 ? 'Page' : 'Pages'})
            </span>
          )}
        </div>

        <div className={styles.controls}>
          <div className={styles.pager}>
            <button
              type="button"
              className={styles.iconBtn}
              onClick={() => goToPage(currentPageNum - 1)}
              disabled={currentPageNum <= 1}
              title="Previous page"
            >
              <ChevronLeft size={16} />
            </button>
            <span className={styles.pageLabel}>
              Page {currentPageNum} / {totalPages}
            </span>
            <button
              type="button"
              className={styles.iconBtn}
              onClick={() => goToPage(currentPageNum + 1)}
              disabled={currentPageNum >= totalPages}
              title="Next page"
            >
              <ChevronRight size={16} />
            </button>
          </div>

          <button
            type="button"
            className={`${styles.toggleBtn} ${autoFollow ? styles.toggleBtnActive : ''}`}
            onClick={() => setAutoFollow((prev) => !prev)}
            title="Automatically follow the page currently being extracted"
          >
            Auto-follow
          </button>

          <button
            type="button"
            className={styles.toggleBtn}
            onClick={() => setCollapsed((prev) => !prev)}
          >
            {collapsed ? <ChevronDown size={14} /> : <ChevronUp size={14} />}
            {collapsed ? 'Expand' : 'Collapse'}
          </button>
        </div>
      </div>

      {!collapsed && (
        <div className={styles.splitGrid}>
          {/* Left Pane: Document Highlight View */}
          <div className={styles.pane}>
            <div className={styles.paneHeader}>
              <span className={styles.paneTitle}>
                <Eye size={15} color="#22d3ee" />
                Document Highlight (Page {currentPageNum})
              </span>
              <span className={styles.legend}>
                <span className={styles.legendItem}>
                  <span className={styles.swatchText} /> Text
                </span>
                <span className={styles.legendItem}>
                  <span className={styles.swatchTable} /> Table
                </span>
                <span className={styles.legendItem}>
                  <span className={styles.swatchImage} /> Figure
                </span>
              </span>
            </div>

            <div className={styles.paneBody}>
              {currentPage?.has_image ? (
                currentImageUrl ? (
                  <div className={styles.pageCanvasWrap}>
                    <img
                      src={currentImageUrl}
                      alt={`Page ${currentPageNum} of ${filename}`}
                      className={styles.pageImg}
                    />
                    <svg
                      className={styles.bboxSvg}
                      viewBox="0 0 1 1"
                      preserveAspectRatio="none"
                    >
                      {blocks
                        .filter((b) => Array.isArray(b.bbox) && b.bbox.length === 4)
                        .map((blk) => {
                          const [x0, y0, x1, y1] = blk.bbox
                          const palette = KIND_STYLE[blk.kind] || KIND_STYLE.text
                          const isSelected = blk.id === selectedBlockId
                          return (
                            <rect
                              key={blk.id}
                              x={x0}
                              y={y0}
                              width={Math.max(0.004, x1 - x0)}
                              height={Math.max(0.004, y1 - y0)}
                              fill={palette.fill}
                              fillOpacity={isSelected ? 0.9 : 0.45}
                              stroke={palette.stroke}
                              strokeWidth={isSelected ? 0.005 : 0.0022}
                              className={styles.bboxRect}
                              onClick={() =>
                                setSelectedBlockId((prev) =>
                                  prev === blk.id ? null : blk.id
                                )
                              }
                            >
                              <title>{`${palette.label}: ${blk.preview || ''}`}</title>
                            </rect>
                          )
                        })}
                    </svg>
                    {currentPage.status === 'extracting' && (
                      <div className={styles.scanBeam} />
                    )}
                  </div>
                ) : (
                  <div className={styles.placeholderState}>
                    <Loader2 size={22} className="spinner" color="#22d3ee" />
                    <span>
                      {imageLoading
                        ? `Rendering Page ${currentPageNum}…`
                        : 'Preparing page preview…'}
                    </span>
                  </div>
                )
              ) : (
                <div className={styles.sourceBlocksList}>
                  {blocks.map((blk) => {
                    const isSelected = blk.id === selectedBlockId
                    return (
                      <button
                        key={blk.id}
                        type="button"
                        className={`${styles.sourceBlockItem} ${
                          isSelected ? styles.sourceBlockItemActive : ''
                        }`}
                        onClick={() =>
                          setSelectedBlockId((prev) =>
                            prev === blk.id ? null : blk.id
                          )
                        }
                      >
                        {blk.preview}
                      </button>
                    )
                  })}
                </div>
              )}
            </div>
          </div>

          {/* Right Pane: Extracted Page Text */}
          <div className={styles.pane}>
            <div className={styles.paneHeader}>
              <span className={styles.paneTitle}>
                <FileText size={15} color="#a78bfa" />
                Extracted Page Text ({(currentPage?.char_count || 0).toLocaleString()} chars · {blocks.length} regions)
              </span>
              <button
                type="button"
                className={styles.toggleBtn}
                onClick={handleCopy}
                disabled={!currentPage?.extracted_markdown}
              >
                {copied ? <Check size={13} color="#34d399" /> : <Copy size={13} />}
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>

            <div className={styles.paneBody}>
              {selectedBlock && (
                <div className={styles.selectedBanner}>
                  <strong>
                    {(KIND_STYLE[selectedBlock.kind] || KIND_STYLE.text).label} Region:
                  </strong>{' '}
                  {selectedBlock.preview}
                </div>
              )}
              <pre className={styles.extractedPre}>
                {renderHighlightedText(
                  currentPage?.extracted_markdown,
                  selectedBlock?.preview
                )}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
