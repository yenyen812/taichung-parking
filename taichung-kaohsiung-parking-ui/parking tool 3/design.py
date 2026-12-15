import json
from pathlib import Path
from html import escape
import streamlit as st
import pandas as pd
import kaohsiung_prediction as kh

def header(demo, results=False):
    st.html("""<style>
    [data-testid="stMain"],[data-baseweb="popover"],[data-testid="stHeader"]{filter:grayscale(1)}
    .lot a:hover,.mast a:hover{text-decoration:underline}
    .counts div:last-child{border-left:1px solid #ccc;padding-left:16px}
    
    [data-testid=stAppViewContainer]{background:#f7f7f7;color:#101010}
    header[data-testid=stHeader]{background:transparent;height:0}
    .block-container{max-width:1300px!important;padding:2rem 4% 4rem!important}
    .mast{display:flex;align-items:center;gap:12px;font:bold 20px system-ui;letter-spacing:1px;color:#101010}
    .mast i{background:#202020;color:white;border-radius:11px;padding:5px 11px;font:bold 22px system-ui}
    .mast span{font:14px system-ui;letter-spacing:1px;color:#585858}
    .mast a{margin-left:auto;color:#202020;font:600 14px system-ui;text-decoration:none}
    [data-testid=stAppViewContainer]:has(.st-key-trip_query){background:white}
    .st-key-trip_query{max-width:720px;margin:clamp(24px,9vh,104px) auto 0}
    .search-heading{text-align:center;font-size:clamp(30px,4vw,46px);font-weight:750;letter-spacing:-1px;margin-bottom:24px}
    .st-key-trip_query [data-testid=stTextInput] input{font-size:17px}
    .st-key-trip_query [data-testid=stPopover] button{border:0;color:#555}
    .st-key-listing,.st-key-mapview,.st-key-demoquery{background:white;border-radius:20px;border:1px solid #dddddd;padding:20px}
    .st-key-preference_bar{background:white;border:1px solid #e4e4e4;border-radius:16px;padding:10px 14px}
    .st-key-preference_bar button{border-radius:999px!important;min-height:36px}
    .st-key-preference_bar button[kind=primary]:disabled{opacity:1;background:#202020;color:white}
    .st-key-preference_bar button[kind=primary]:disabled p{color:white}
    .stButton button[kind=primary]{background:#202020;border:none;border-radius:10px}
    .lot{background:white;border:1px solid #dddddd;border-radius:16px;padding:16px;margin-bottom:4px;color:#101010}
    .lot strong{font-size:17px}.lot small{color:#585858}.lot a{float:right;color:#202020!important;font-weight:600;text-decoration:none;font-size:14px}
    .counts{display:flex;margin:12px 0 8px;background:#f2f2f2;border-radius:12px;padding:10px 14px;align-items:center;gap:10px}
    .counts div{flex:1}.counts b{display:block;font-size:25px;line-height:1.25}.counts div:last-child b{color:#101010}
    .counts span{color:#858585}
    @media(max-width:760px){.mast span{display:none}.block-container{padding:16px!important}}
    </style>""")
    link = '<a href="?" target="_self">回到正式查詢 ↗</a>' if demo else ''
    st.html('<div class="mast"><i>P</i> DTISI <span>智慧停車指南</span>'+link+'</div>')
def sample():
    parks=json.loads((Path(__file__).parent/'data/arena_example.json').read_text())['CarParks']
    table=kh._load(kh.TABLE.stat().st_mtime_ns)
    live=[dict(CarParkID=p['CarParkID'],AvailableSpaces=4+(i*13)%36,TotalSpaces=60)
          for i,p in enumerate(parks) if p['CarParkID'] in table]
    return parks,live

def trend(park,arrival):
    if arrival is None:
        return
    series=kh._load(kh.TABLE.stat().st_mtime_ns).get(park)
    if not series:
        return
    pos=arrival.weekday()*288+arrival.hour*12+arrival.minute//5
    start=arrival.floor('5min')
    df=pd.DataFrame({'時間':[(start+pd.Timedelta(minutes=5*i)).strftime('%m/%d %H:%M') for i in range(-12,13)],
                     '空位':[series[(pos+i)%2016] for i in range(-12,13)]})
    import altair as alt
    axis=alt.X('時間:N',sort=None,axis=alt.Axis(title=None,labelAngle=0,values=df.時間[::6].tolist(),labelExpr="slice(datum.label,6)"))
    chart=alt.Chart(df).encode(x=axis,y=alt.Y('空位:Q',title='格',scale=alt.Scale(zero=True)),tooltip=['時間','空位'])
    point=chart.transform_filter(alt.datum.時間==df.時間.iloc[12])
    st.markdown("**抵達前後一小時的預估空位**")
    st.altair_chart((chart.mark_area(color='#393939',opacity=.12)+chart.mark_line(color='#202020')+point.mark_circle(size=115,color='black',stroke='white',strokeWidth=2,opacity=1)).properties(height=155),use_container_width=True)


def parking_tooltip(cycling=False, charging=False):
    """Map hover card. Values interpolated by deck.gl are escaped by the caller."""
    second_card = "" if charging else """
    <div style="flex:1;background:#1c1c1c;color:white;padding:11px 12px;border-radius:12px">
      <div style="font-size:12px;color:#ddd">{second_label}</div>
      <b style="display:block;font-size:26px;line-height:1.35">{estimate}</b>
      <div style="font-size:12px;color:#ddd">{when_label}</div>
    </div>"""
    fact_row = "" if cycling else '<div style="display:flex;justify-content:space-between;align-items:center;font-size:13px;margin-top:6px"><span>{fact_label}</span><strong>{fact_value}</strong></div>'
    return {
        "html": """
<div class="parking-summary" style="padding:16px 17px 13px">
  <div style="display:flex;align-items:center;gap:10px">
    <div style="flex:none;display:grid;place-items:center;width:36px;height:36px;background:#171717;color:white;border-radius:11px;font-size:19px;font-weight:750">{symbol}</div>
    <div style="min-width:0">
      <div style="font-size:17px;line-height:1.35;font-weight:750;overflow-wrap:anywhere">{title}</div>
      <div style="font-size:12px;color:#686868;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{subtitle}</div>
    </div>
  </div>
  <div style="display:flex;margin:14px 0 12px;gap:6px;font-variant-numeric:tabular-nums">
    <div style="flex:1;background:#f1f1f1;padding:11px 12px;border-radius:12px">
      <div style="font-size:12px;color:#555">{live_label}</div>
      <b style="display:block;font-size:26px;line-height:1.35">{live_count}</b>
      <div style="font-size:12px;color:#595959">{state}</div>
    </div>
""" + second_card + """
  </div>
  <div style="display:flex;justify-content:space-between;align-items:center;font-size:13px"><span>步行 {walk} 分鐘</span><strong>{distance} 公尺</strong></div>
""" + fact_row + """</div>
<div style="background:#fafafa;border-top:1px solid #eee;padding:10px 17px;font-size:12px;font-weight:600;display:flex;justify-content:space-between"><span>點選標記查看詳情與導航</span><span>↗</span></div>
""",
        "style": {"backgroundColor":"#fff","color":"#151515","borderRadius":"18px",
                  "width":"min(300px, 78vw)","boxShadow":"0 8px 30px #0002, 0 1px 5px #0001",
                  "padding":"0","overflow":"hidden","lineHeight":"1.45",
                  "fontFamily":"system-ui, sans-serif","pointerEvents":"none"}
    }


def follow_marker():
    # deck.gl sets transform to the pointer position. Offset it without changing that transform.
    st.html("""<script>
    (() => {
      window.dtisiTooltipObserver?.disconnect();
      const reposition = tip => {
        if (!tip.querySelector('.parking-summary') || !tip.offsetWidth) return;
        const box = tip.offsetParent.getBoundingClientRect();
        const matrix = new DOMMatrix(tip.style.transform);
        const w = tip.offsetWidth, h = tip.offsetHeight;
        const offset = (x, size, min, max) => {
          const position = x + size + 16 <= max ? x + 16 : x - size - 16;
          return Math.max(min, Math.min(max - size, position)) - x;
        };
        const dx = offset(matrix.m41,w,Math.max(0,-box.left)+6,Math.min(box.width,innerWidth-box.left)-6);
        const dy = offset(matrix.m42,h,Math.max(0,-box.top)+6,Math.min(box.height,innerHeight-box.top)-6);
        const shift = Math.round(dx)+'px '+Math.round(dy)+'px';
        if (tip.dataset.shift !== shift || !tip.style.translate) {
          tip.dataset.shift = shift;
          tip.style.translate = shift;
        }
      };
      const watcher = new MutationObserver(changes => {
        for (const {target} of changes)
          if (target.classList?.contains('deck-tooltip')) reposition(target);
      });
      watcher.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['style']});
      window.dtisiTooltipObserver = watcher;
    })();
    </script>""", unsafe_allow_javascript=True)


def detail_summary(m, address, extra=()):
    second_card = f"""<div>{m['second_label']}<b>{m['estimate']}</b><small>{m['when_label']}</small></div>""" if "second_label" in m else ""
    fact_row = (f'<div class="fact"><span>{m["fact_label"]}</span><strong>{m["fact_value"]}</strong></div>'
                if "fact_label" in m else "")
    facts = "".join(
        f'<div class="fact"><span>{escape(str(label))}</span><strong>{escape(str(value))}</strong></div>'
        for label, value in extra
    )
    st.html(f"""
    <style>
    .park-detail{{font:14px/1.5 system-ui;color:#191919}}
    .park-detail .heading{{display:flex;gap:13px;align-items:center}}
    .park-detail .badge{{background:#181818;color:white;font-size:23px;font-weight:bold;
        min-width:46px;line-height:46px;text-align:center;border-radius:14px}}
    .park-detail .title{{font-size:21px;font-weight:750;line-height:1.3}}
    .park-detail small{{font-size:13px;color:#666}}
    .park-detail .pair{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:18px 0 10px}}
    .park-detail .pair div{{background:#f2f2f2;padding:14px;border-radius:16px}}
    .park-detail .pair div:only-child{{grid-column:1 / -1}}
    .park-detail .pair div:last-child{{background:#191919;color:white}}
    .park-detail .pair div:last-child small{{color:#ddd}}
    .park-detail b{{display:block;font-size:30px;font-weight:700;font-variant-numeric:tabular-nums}}
    .park-detail .fact{{display:flex;justify-content:space-between;gap:8px;border-bottom:1px solid #eee;padding:10px 2px}}
    .park-detail .fact span{{flex:none}}
    .park-detail .fact strong{{text-align:right;overflow-wrap:anywhere}}
    .park-detail .heading div{{min-width:0;overflow-wrap:anywhere}}
    </style>
    <section class="park-detail">
      <div class="heading"><span class="badge">{m['symbol']}</span><div>
        <div class="title">{m['title']}</div>
        <small>{escape(str(address or ''))}</small>
      </div></div>
      {('<div style="margin-top:10px;font-weight:600">★ '+m['subtitle']+'</div>') if m['symbol'] in ('★', '1', '2', '3') else ''}
      <div class="pair">
        <div>{m['live_label']}<b>{m['live_count']}</b><small>{m['state']}</small></div>
        {second_card}
      </div>
      <div class="fact"><span>步行至目的地</span><strong>{m['walk']} 分鐘 · {m['distance']} 公尺</strong></div>
      {fact_row}
      {facts}
    </section>""")
