import { ArrowUpRight, Landmark, Leaf, Waves } from 'lucide-react'

const routes = [
  { title: 'Karaköy’den Boğaz kıyısına', detail: 'Mimari · sahil · 2 saat', icon: Landmark, tone: 'stone' },
  { title: 'Fener – Balat yokuşları', detail: 'Mahalle dokusu · fotoğraf', icon: Leaf, tone: 'terracotta' },
  { title: 'Kuzguncuk sabah molası', detail: 'Sakinlik · kahve · yürüyüş', icon: Waves, tone: 'green' },
]

export default function InspirationGrid() {
  return (
    <section className="inspiration" aria-labelledby="inspiration-title">
      <div className="inspiration-heading">
        <div>
          <span className="eyebrow">İLHAM AL</span>
          <h2 id="inspiration-title">İstanbul’u kendi ritminde keşfet</h2>
        </div>
        <a className="text-link" href="#planla">Kendi rotanı oluştur <ArrowUpRight size={16} /></a>
      </div>
      <div className="inspiration-grid">
        {routes.map(({ title, detail, icon: Icon, tone }) => (
          <a className={`inspiration-card ${tone}`} href="#planla" key={title}>
            <span className="inspiration-icon"><Icon size={22} strokeWidth={1.7} /></span>
            <span className="inspiration-copy"><strong>{title}</strong><small>{detail}</small></span>
            <ArrowUpRight className="inspiration-arrow" size={18} />
          </a>
        ))}
      </div>
    </section>
  )
}
