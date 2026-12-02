const lum = (hex: string) => { const v = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255); return 0.299 * v[0] + 0.587 * v[1] + 0.114 * v[2]; };

/** A football shirt in the side's own colour, with a number if there is one. */
export const Shirt = ({ colour, number, size = 72, vest = false }: { colour: string; number?: number | null; size?: number; vest?: boolean }) => {
  const ink = lum(colour) > 0.6 ? '#14211b' : '#ffffff';
  return <svg viewBox="0 0 100 100" width={size} height={size} aria-hidden="true" className="shirt-svg">
    <path d="M33 9C39 18 61 18 67 9L90 20C94 24 97 34 98 45L80 50L75 42V90C75 92 73 93 71 93H29C27 93 25 92 25 90V42L20 50L2 45C3 34 6 24 10 20Z" fill={colour} stroke="rgba(10,25,18,.22)" strokeWidth="1.2" />
    <path d="M33 9C39 18 61 18 67 9" fill="none" stroke={ink} strokeOpacity=".55" strokeWidth="3" />
    <path d="M3 41L20 46M97 41L80 46" stroke={ink} strokeOpacity=".4" strokeWidth="2.4" />
    {number != null && <text x="50" y="68" textAnchor="middle" fill={ink} style={{ font: '800 34px var(--display)', letterSpacing: '-.03em' }}>{number}</text>}
    {vest && <g><circle cx="78" cy="82" r="13" fill="#b51f4f" stroke="#fff" strokeWidth="3" /><path d="M69 82h5l2-5 4 10 2-5h5" fill="none" stroke="#fff" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" /></g>}
  </svg>;
};
