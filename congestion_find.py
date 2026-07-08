import streamlit as st
import pandas as pd
import requests
from datetime import datetime, timedelta, timezone


st.set_page_config(page_title="Drive-Time Congestion", layout='wide')
st.title("Drive-Time Congestion Sampler")
st.caption(
    "Samples driving time from each origin to one destination across several "
    "departure hours using the HERE Routing API, then computes a Travel Time "
    "Index (TTI = traffic time / free-flow time) for each origin and hour."
)

def valid_latlng(s):
    try:
        a, b = s.split(",")
        float(a)
        float(b)
        return True
    except Exception:
        return False

with st.sidebar:
    st.header("Settings")
    api_key = st.text_input(
        'HERE API key', type='password',
        help='Your HERE Routing API key from developer.here.com.')
    out_name = st.text_input("Output file name", value='congestion.csv')

    st.divider()
    st.caption("The default is for CST at 6am, 8am, 12pm, 3pm, 5pm, and 7pm ")
    days_ahead = st.number_input("Choose the day from today (tomorrow is 1, HERE does not accept current day)",
                          min_value=1, max_value=7, value=1)
    utc_offset = st.number_input("UTC offset (hours)", min_value=-12, max_value=14, value=-5, step=1,
                                 help="Offset for the departure timestamps. Central time is -5 in summer "
                                 "(DST) and -6 in winter. Set this to the destination's local offset")
    hours = st.multiselect(
        "Hour(s) of departure (24hr)", options=list(range(24)),
        default=[6, 8, 12, 15, 17, 19],
        help="Each origin is sampled at these hours, departing tomorrow"
    )

col1, col2 = st.columns([1, 2])

with col1:
    st.subheader("Destination")
    destination = st.text_input(
        "Destination (lat, lng)", value="",
        placeholder="32.8998,-97.0403",
        help="The single point every route ends at. Format: lat, lng"
    )

with col2:
    st.subheader("Origin(s)")
    st.caption("One row per departure point. You can paste rows straight into "
               "the table, and use the + to add more.")
    seed = pd.DataFrame([
        {"name": "Dallas - Downtown", "lat": 32.77670, "lng": -96.79700},
        {"name": "Fort Worth - Downtown", "lat": 32.75550, "lng": -97.33080},
        {"name": "Plano - West", "lat": 33.02500, "lng": -96.83000}
    ])
    origins_df = st.data_editor(
        seed,
        num_rows='dynamic',
        use_container_width=True,
        column_config={"name": st.column_config.TextColumn("name", required=True),
            "lat": st.column_config.NumberColumn("lat", format="%.5f", required=True),
            "lng": st.column_config.NumberColumn("lng", format="%.5f", required=True)
        },
        key='origins'
    )

run = st.button("Run sampling", type='primary')

if run:
    problems = []
    if not api_key:
        problems.append("Enter your HERE API key.")
    if not valid_latlng(destination.strip()):
        problems.append("Destination must be in 'lat,lng' format, e.g. 32.8998,-97.0403")
    if not hours:
        problems.append('Pick at least one departure hour.')

    origins = origins_df.dropna(subset=['name', 'lat', 'lng'])
    origins = origins[origins['name'].astype(str).str.strip() != ""]
    if origins.empty:
        problems.append("Add at least one origin with a name, lat, and lng.")
    if problems:
        for p in problems:
            st.error(p)
        st.stop()

    dest = destination.strip()
    key = api_key.strip()
    tz = timezone(timedelta(hours=int(utc_offset)))
    tomorrow = (datetime.now(tz) + timedelta(days=days_ahead)).date()
    url = "https://router.hereapi.com/v8/routes"

    total = len(origins) * len(hours)
    progress = st.progress(0.0, text='Starting . . .')
    rows = []
    failures = []
    done = 0

    for _, o in origins.iterrows():
        name = str(o['name']).strip()
        lat = float(o['lat'])
        lng = float(o['lng'])
        origin_str = f'{lat},{lng}'
        for hour in sorted(hours):
            depart = datetime(tomorrow.year, tomorrow.month, tomorrow.day,
                              hour, 0,0, tzinfo=tz)
            params = {
                'transportMode': 'car',
                'origin': origin_str,
                'destination': dest,
                'return': 'summary',
                'departureTime': depart.isoformat(),
                'apikey': key
            }
            data = None
            try:
                resp = requests.get(url, params=params, timeout=15)
                data = resp.json()
                s = data['routes'][0]['sections'][0]['summary']
                traffic_min = round(s['duration'] / 60, 1)
                base_min = round(s['baseDuration'] / 60, 1)
                tti = round(traffic_min / base_min, 2) if base_min else None
                rows.append({
                    "corridor": name,
                    "lat": lat,
                    "lng": lng,
                    "hour": hour,
                    "depart_label": f"{hour:02d}:00",
                    "traffic_min": traffic_min,
                    "freeflow_min": base_min,
                    "tti": tti
                })
            except Exception as e:
                msg = str(e)
                try:
                    msg = data.get('title') or data.get('error_description') or msg
                except Exception:
                    pass
                failures.append(f"{name} @ {hour:02d}:00 -> {msg}")
            done += 1
            progress.progress(done / total, text = f"{done}/{total} requests")

    progress.empty()

    if not rows:
        st.error('No successful requests. Check the API Key and coordinates')
        if failures:
            with st.expander(f'{len(failures)} failures'):
                st.code("\n".join(failures))
        st.stop()

    result = pd.DataFrame(rows)

    st.success(f"Sampled {len(result)} rows. Use the download button to save CSV")
    st.download_button(
        "Download CSV",
        data=result.to_csv(index=False).encode("utf-8"),
        file_name=out_name,
        mime="text/csv"
    )

    st.dataframe(result, use_container_width=True)

    summary = (
        result.groupby("corridor")["tti"].mean()
        .round(2).sort_values().reset_index()
        .rename(columns={"tti": "avg_tti"})
    )
    st.subheader("Average TTI by origin (lower = freer flowing")
    st.dataframe(summary, use_container_width=True)

    if failures:
        with st.expander(f"{len(failures)} failed requests"):
            st.code("\n".join(failures))