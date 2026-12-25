"""Package the Windows standalone icon and Atlas XAML artwork for AppKit."""
from pathlib import Path
import struct
import sys
import xml.etree.ElementTree as ET


def beacon_icns():
    # Both ICO and modern ICNS can contain the original PNG frames verbatim.
    ico = Path('assets/RelayHarbor-Beacon.ico').read_bytes()
    reserved, kind, count = struct.unpack_from('<HHH', ico)
    if (reserved, kind) != (0, 1):
        raise ValueError('Expected a Windows icon')
    frames = {}
    for i in range(count):
        width, height, length, offset = struct.unpack_from('<BB6xII', ico, 6 + i * 16)
        png = ico[offset:offset + length]
        size = width or 256
        if (width == height and len(png) == length and png.startswith(b'\x89PNG\r\n\x1a\n')
                and struct.unpack_from('>II', png, 16) == (size, size)):
            frames[size] = png
    # Standard sizes, then Retina representations for 16, 32 and 128 points.
    entries = [(b'icp4', 16), (b'icp5', 32), (b'ic07', 128), (b'ic08', 256),
               (b'ic11', 32), (b'ic12', 64), (b'ic13', 256)]
    data = b''.join(struct.pack('>4sI', key, len(frames[px]) + 8) + frames[px]
                    for key, px in entries)
    return struct.pack('>4sI', b'icns', len(data) + 8) + data


root = ET.parse('windows/Standalone.xaml')
out = Path(sys.argv[1])
(out / 'RelayHarbor.icns').write_bytes(beacon_icns())
names = {}
parents = {}
for element in root.iter():
    element.tag = element.tag.split('}')[-1]
    name = element.get('{http://schemas.microsoft.com/winfx/2006/xaml}Name')
    if name:
        names[name] = element
    parents.update((child, element) for child in element)

def paint(element, field, color):
    if color.startswith('{'):
        color = '#2563EB'
    if len(color) == 9 and color.startswith('#'):
        element.set('stop-opacity' if field == 'stop-color' else field + '-opacity', str(int(color[1:3], 16) / 255))
        color = '#' + color[3:]
    element.set(field, color)


for name in ('NavHome NavSubscriptions NavNodes NavResidential NavApps NavDiagnostics NavSettings '
             'RefreshTop Beacon TakeoverLocal TakeoverSystem TakeoverTun NodeCell IPCell TrafficCell '
             'OpenSub ProbeAll GoResidential GoApps ProbeChatGPT ProbeClaude ProbeGemini ProbeYouTube').split():
    item = names[name]
    while item.find('.//Canvas') is None:
        item = parents[item]
    canvas = item.find('.//Canvas')
    svg = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', width='48', height='48',
                     viewBox='0 0 24 24', fill='none')
    if name == 'Beacon':
        svg.attrib.update(width='432', height='336', viewBox='0 0 144 112')
    for index, shape in enumerate(canvas):
        if shape.tag == 'Ellipse':
            rx, ry = float(shape.get('Width')) / 2, float(shape.get('Height')) / 2
            ellipse = ET.SubElement(svg, 'ellipse', rx=str(rx), ry=str(ry),
                          cx=str(float(shape.get('Canvas.Left', 0)) + rx),
                          cy=str(float(shape.get('Canvas.Top', 0)) + ry))
            paint(ellipse, 'fill', shape.get('Fill'))
            continue
        if shape.tag == 'Rectangle':
            ET.SubElement(svg, 'rect', width=shape.get('Width'), height=shape.get('Height'),
                          y=shape.get('Canvas.Top'), rx=shape.get('RadiusX'), fill=shape.get('Fill'))
            continue
        path = ET.SubElement(svg, 'path', d=shape.attrib['Data'])
        if shape.get('Stroke'):
            path.attrib.update({'stroke': '#2563EB' if shape.get('Stroke').startswith('{') else shape.get('Stroke'),
                                'stroke-width': shape.get('StrokeThickness', '1.8'),
                                'stroke-linecap': 'round', 'stroke-linejoin': 'round'})
        if shape.get('Fill'):
            paint(path, 'fill', shape.get('Fill'))
        rotate = shape.find('.//RotateTransform')
        if rotate is not None:
            path.set('transform', f"rotate({rotate.get('Angle')} 12 12)")
        stops = shape.findall('.//GradientStop')
        if stops:
            gradient = ET.SubElement(ET.SubElement(svg, 'defs'), 'linearGradient', id=f'g{index}', x2='100%', y2='0%' if name == 'Beacon' else '100%')
            for stop in stops:
                paint(ET.SubElement(gradient, 'stop', offset=stop.get('Offset')), 'stop-color', stop.get('Color'))
            path.set('fill', f'url(#g{index})')
    ET.ElementTree(svg).write(out / (name + '.svg'))
