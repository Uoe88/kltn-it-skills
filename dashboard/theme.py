"""Bảng màu và giao diện chung (Streamlit + Plotly)."""
LIGHT, SAGE, GREEN, TEAL, DARK = "#E6E6E6", "#BAC8B1", "#7B9669", "#6C8480", "#404E3B"
# Thang liên tục (heatmap): nhạt -> đậm. Xếp theo độ sáng giảm dần nên đọc được cả khi in đen trắng.
SEQ = [[0.0, LIGHT], [0.35, SAGE], [0.7, GREEN], [1.0, DARK]]
# Chuỗi màu rời rạc: DARK và GREEN tách biệt về độ sáng; TEAL gần GREEN nên khi >3 nhóm hãy dùng thêm nhãn trực tiếp.
COLORWAY = [DARK, GREEN, TEAL, SAGE]
CSS = f"""
<style>
h1, h2, h3, h4 {{ color: {DARK}; }}
[data-testid="stMetric"] {{ background: {SAGE}; padding: 12px 16px; border-radius: 8px; }}
[data-testid="stMetricLabel"], [data-testid="stMetricValue"] {{ color: {DARK}; }}
.stTabs [aria-selected="true"] {{ color: {DARK}; }}
.note {{ border-left: 4px solid {GREEN}; background: {SAGE}55; padding: 8px 12px; border-radius: 4px; color: {DARK}; }}

section[data-testid="stSidebar"] {{ width: 360px !important; min-width: 360px !important; }}
section[data-testid="stSidebar"] [role="radiogroup"] label {{ align-items: flex-start !important; padding: 6px 0 !important; }}
section[data-testid="stSidebar"] [role="radiogroup"] label p {{
    font-size: 17px !important; line-height: 1.45 !important;
    white-space: normal !important; overflow-wrap: anywhere !important; }}
h1 {{ font-size: 2.2rem !important; }}
[data-testid="stMetricValue"] {{ font-size: 2rem; }}
</style>
"""

# CSS = f"""

# section[data-testid="stSidebar"] {{ width: 360px !important; min-width: 360px !important; }}
# section[data-testid="stSidebar"] [role="radiogroup"] label {{ align-items: flex-start !important; padding: 6px 0 !important; }}
# section[data-testid="stSidebar"] [role="radiogroup"] label p {{
#     font-size: 17px !important; line-height: 1.45 !important;
#     white-space: normal !important; overflow-wrap: anywhere !important; }}
# h1 {{ font-size: 2.2rem !important; }}
# [data-testid="stMetricValue"] {{ font-size: 2rem; }}

# <style>
# h1, h2, h3, h4 {{ color: {DARK}; }}
# [data-testid="stMetric"] {{ background: {SAGE}; padding: 12px 16px; border-radius: 8px; }}
# [data-testid="stMetricLabel"], [data-testid="stMetricValue"] {{ color: {DARK}; }}
# .stTabs [aria-selected="true"] {{ color: {DARK}; }}
# .note {{ border-left: 4px solid {GREEN}; background: {SAGE}55; padding: 8px 12px; border-radius: 4px; color: {DARK}; }}
# </style>
# """
FS = 16  

def apply(st):
    """Đăng ký template Plotly + CSS. Gọi 1 lần ở đầu app."""
    import plotly.graph_objects as go
    import plotly.io as pio
    pio.templates["skills"] = go.layout.Template(layout=go.Layout(
        font=dict(color=DARK, size=FS),                                   
        title=dict(font=dict(size=FS + 4)),                              
        colorway=COLORWAY,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(gridcolor=SAGE, linecolor=TEAL, zerolinecolor=TEAL,
                   automargin=True, tickfont=dict(size=FS - 1), title=dict(font=dict(size=FS))),
        yaxis=dict(gridcolor=SAGE, linecolor=TEAL, zerolinecolor=TEAL,
                   automargin=True, tickfont=dict(size=FS - 1), title=dict(font=dict(size=FS))),  
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=FS - 1)),     
        hoverlabel=dict(font=dict(size=FS - 1)),                         
        coloraxis=dict(colorscale=SEQ, colorbar=dict(outlinecolor=TEAL, tickfont=dict(size=FS - 1))),
    ), data=dict(bar=[go.Bar(marker=dict(line=dict(color=DARK, width=0.8)))]))
    pio.templates.default = "skills"
    st.markdown(CSS, unsafe_allow_html=True)

# def apply(st):
#     """Đăng ký template Plotly + CSS. Gọi 1 lần ở đầu app."""
#     import plotly.graph_objects as go
#     import plotly.io as pio
#     pio.templates["skills"] = go.layout.Template(layout=go.Layout(
#         font=dict(color=DARK), colorway=COLORWAY,
#         paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
#         xaxis=dict(gridcolor=SAGE, linecolor=TEAL, zerolinecolor=TEAL),
#         yaxis=dict(gridcolor=SAGE, linecolor=TEAL, zerolinecolor=TEAL),
#         legend=dict(bgcolor="rgba(0,0,0,0)"),
#         coloraxis=dict(colorscale=SEQ, colorbar=dict(outlinecolor=TEAL)),
#     ), data=dict(bar=[go.Bar(marker=dict(line=dict(color=DARK, width=0.8)))]))  # viền tối: #7B9669/#BAC8B1 trên nền #E6E6E6 chỉ đạt tương phản 2.6/1.4
#     pio.templates.default = "skills"
#     st.markdown(CSS, unsafe_allow_html=True)
