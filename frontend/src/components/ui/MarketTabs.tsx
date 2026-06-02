import { useYugStore } from '@/store'
import type { Market } from '@/lib/types'
import { MARKET_LABELS } from '@/lib/types'

const MARKETS: Market[] = ['NIFTY_INDEX', 'BANKNIFTY_INDEX', 'SENSEX_INDEX']

export function MarketTabs() {
  const { activeMarket, setActiveMarket, allAligned, alignedState } = useYugStore()

  return (
    <div className="flex flex-nowrap items-center gap-2 overflow-x-auto pb-1 [-ms-overflow-style:none] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
      {MARKETS.map((m) => (
        <button
          key={m}
          onClick={() => setActiveMarket(m)}
          className={`nav-item relative min-h-[44px] shrink-0 border border-panel-border/80 bg-white/80 px-4 ${activeMarket === m ? 'active' : ''}`}
        >
          {MARKET_LABELS[m]}
        </button>
      ))}
      {allAligned && alignedState && (
        <span className="ml-1 flex shrink-0 items-center gap-2 rounded-full border border-brand-secondary/10 bg-panel-muted/85 px-3.5 py-2 text-xs font-semibold uppercase tracking-[0.16em] text-brand-secondary">
          <span className="h-2 w-2 rounded-full bg-bullish-text" />
          All three aligned
        </span>
      )}
    </div>
  )
}
