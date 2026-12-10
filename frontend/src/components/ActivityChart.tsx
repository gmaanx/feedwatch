interface ActivityPoint {
  date: string
  runs: number
  succeeded: number
  failed: number
  new_records: number
  updated_records: number
}

export function ActivityChart({ data }: { data: ActivityPoint[] }) {
  if (!data.length) {
    return (
      <div className="flex h-48 items-center justify-center text-sm text-zinc-500">
        No activity recorded yet
      </div>
    )
  }

  const maxRecords = Math.max(
    1,
    ...data.map((d) => d.new_records + d.updated_records)
  )
  const width = 680
  const height = 210
  const padLeft = 36
  const padRight = 12
  const padTop = 16
  const padBottom = 32
  const innerW = width - padLeft - padRight
  const innerH = height - padTop - padBottom
  const barStep = innerW / data.length
  const barWidth = Math.max(8, Math.min(24, barStep - 8))

  const ticks = [0, Math.ceil(maxRecords / 2), maxRecords]

  return (
    <div className="w-full overflow-x-auto">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-500">
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-xs bg-teal-700" aria-hidden="true" />
            New records
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-xs bg-zinc-400" aria-hidden="true" />
            Updated records
          </span>
        </div>
        <span className="font-mono">Last 14 days (UTC)</span>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-52 w-full min-w-[460px]"
        role="img"
        aria-label="14-day collection activity chart showing new and updated records"
      >
        {ticks.map((tick) => {
          const y = padTop + innerH - (tick / maxRecords) * innerH
          return (
            <g key={tick}>
              <line
                x1={padLeft}
                x2={width - padRight}
                y1={y}
                y2={y}
                stroke="#e4e4e7"
                strokeWidth="1"
              />
              <text
                x={padLeft - 6}
                y={y + 4}
                textAnchor="end"
                className="fill-zinc-400 font-mono text-[10px]"
              >
                {tick}
              </text>
            </g>
          )
        })}

        {data.map((point, idx) => {
          const x = padLeft + idx * barStep + (barStep - barWidth) / 2
          const newH = (point.new_records / maxRecords) * innerH
          const updH = (point.updated_records / maxRecords) * innerH
          const newY = padTop + innerH - newH
          const updY = newY - updH
          const showLabel = idx % 2 === 0 || idx === data.length - 1

          return (
            <g key={point.date}>
              <title>
                {`${point.date}: ${point.runs} run(s), ${point.new_records} new, ${point.updated_records} updated, ${point.failed} failed`}
              </title>
              {point.updated_records > 0 ? (
                <rect
                  x={x}
                  y={updY}
                  width={barWidth}
                  height={Math.max(2, updH)}
                  rx={2}
                  fill="#a1a1aa"
                />
              ) : null}
              {point.new_records > 0 ? (
                <rect
                  x={x}
                  y={newY}
                  width={barWidth}
                  height={Math.max(2, newH)}
                  rx={2}
                  fill="#0f766e"
                />
              ) : null}
              {point.new_records === 0 && point.updated_records === 0 ? (
                <rect
                  x={x}
                  y={padTop + innerH - 2}
                  width={barWidth}
                  height={2}
                  fill="#e4e4e7"
                />
              ) : null}
              {showLabel ? (
                <text
                  x={x + barWidth / 2}
                  y={height - 10}
                  textAnchor="middle"
                  className="fill-zinc-500 font-mono text-[10px]"
                >
                  {point.date.slice(5)}
                </text>
              ) : null}
            </g>
          )
        })}
      </svg>
    </div>
  )
}
