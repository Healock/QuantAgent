import React from 'react';

type EquityPoint = {
  value: number;
};

export function MiniEquityChart({ curve }: { curve: EquityPoint[] }) {
  const points = curve.length > 1 ? curve : [{ value: 0 }, { value: 0 }];
  const values = points.map(point => point.value);
  const min = Math.min(...values, 0);
  const max = Math.max(...values, 0);
  const span = max - min || 1;
  const width = 320;
  const height = 90;
  const polyline = points.map((point, index) => {
    const x = points.length === 1 ? width : (index / (points.length - 1)) * width;
    const y = height - ((point.value - min) / span) * height;
    return `${x.toFixed(2)},${y.toFixed(2)}`;
  }).join(' ');

  return (
    <svg className="qc-equity-chart" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none">
      <line x1="0" x2={width} y1={height - ((0 - min) / span) * height} y2={height - ((0 - min) / span) * height} className="qc-equity-chart__zero" />
      <polyline points={polyline} className="qc-equity-chart__line" />
    </svg>
  );
}
