use super::{Details, Quarter};
use anyhow::{Result, ensure};
use std::fs::File;
use std::io::{Seek, Write};
pub(super) struct Row {
    pub ad: bool,
    pub fields: [String; 7],
    pub seconds: i64,
    pub count: i64,
}

const TYPES: &str = r#"<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>"#;
const ROOT: &str = r#"<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>"#;
const BOOK: &str = r#"<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Основной отчёт" sheetId="1" r:id="rId1"/></sheets><calcPr calcId="0" fullCalcOnLoad="1"/></workbook>"#;
const REL: &str = r#"<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>"#;
const STYLE: &str = r#"<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="[hh]:mm:ss"/></numFmts>
<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="5"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF20466A"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFFFF2BD"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEAF2F8"/></patternFill></fill></fills>
<borders count="1"><border/></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="7"><xf xfId="0"/><xf xfId="0" fontId="1" fillId="2" applyFill="1" applyFont="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
<xf xfId="0" fillId="3" applyFill="1"/><xf xfId="0" numFmtId="164" applyNumberFormat="1"/>
<xf xfId="0" fillId="4" applyFill="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
<xf xfId="0" numFmtId="164" fillId="3" applyFill="1" applyNumberFormat="1"/><xf xfId="0" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>"#;

// XLSX uses a ZIP container. Write stored entries incrementally, without external processes.
struct Entry<'a> {
    out: &'a mut std::io::BufWriter<File>,
    crc: u32,
    len: u32,
}
fn table() -> [u32; 256] {
    std::array::from_fn(|i| {
        let mut n = i as u32;
        for _ in 0..8 {
            n = if n & 1 == 0 {
                n >> 1
            } else {
                (n >> 1) ^ 0xedb88320
            };
        }
        n
    })
}
impl Write for Entry<'_> {
    fn write(&mut self, b: &[u8]) -> std::io::Result<usize> {
        static TABLE: std::sync::LazyLock<[u32; 256]> = std::sync::LazyLock::new(table);
        self.len = self
            .len
            .checked_add(b.len() as u32)
            .ok_or_else(|| std::io::Error::other("XLSX too large"))?;
        let t = &*TABLE;
        for &byte in b {
            self.crc = (self.crc >> 8) ^ t[((self.crc as u8) ^ byte) as usize];
        }
        self.out.write_all(b)?;
        Ok(b.len())
    }
    fn flush(&mut self) -> std::io::Result<()> {
        self.out.flush()
    }
}
fn date(s: &str) -> String {
    let mut parts = s.split('-').collect::<Vec<_>>();
    parts.reverse();
    parts.join(".")
}
fn cell(w: &mut Entry<'_>, addr: &str, value: &str, style: u8) -> Result<()> {
    if value.trim().is_empty() {
        write!(w, r#"<c r="{addr}" s="2"/>"#)?;
        return Ok(());
    }
    let mut v = String::new();
    for ch in value
        .chars()
        .filter(|c| !c.is_control() && !matches!(*c, '\u{fffe}' | '\u{ffff}'))
    {
        match ch {
            '&' => v.push_str("&amp;"),
            '<' => v.push_str("&lt;"),
            '>' => v.push_str("&gt;"),
            _ => v.push(ch),
        }
    }
    write!(
        w,
        r#"<c r="{addr}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{v}</t></is></c>"#
    )?;
    Ok(())
}
fn sheet(w: &mut Entry<'_>, q: &Quarter, h: &Details, rows: &[Row]) -> Result<()> {
    let ads = rows.first().is_some_and(|r| r.ad);
    let last = if ads { "G" } else { "J" };
    let before = if ads { "F" } else { "I" };
    ensure!(rows.len() < 1048500, "Too many report rows");
    write!(
        w,
        r#"<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetPr><pageSetUpPr fitToPage="1"/></sheetPr><sheetViews><sheetView workbookViewId="0"><pane ySplit="8" topLeftCell="A9" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>"#
    )?;
    for (i, width) in [30, 30, 30, 30, 19, 26, 26, 14, 16, 19].iter().enumerate() {
        let n = i + 1;
        write!(
            w,
            r#"<col min="{n}" max="{n}" width="{width}" customWidth="1"/>"#
        )?;
    }
    write!(
        w,
        r#"</cols><sheetData><row r="1" ht="30" customHeight="1">"#
    )?;
    cell(
        w,
        "A1",
        if ads {
            "ОТЧЕТ ОБ ИСПОЛЬЗОВАНИИ МУЗЫКАЛЬНЫХ ПРОИЗВЕДЕНИЙ В РЕКЛАМЕ"
        } else {
            "ЕДИНЫЙ ОТЧЕТ ОБ ИСПОЛЬЗОВАНИИ ПРОИЗВЕДЕНИЙ, ФОНОГРАММ И ИСПОЛНЕНИЙ"
        },
        1,
    )?;
    write!(w, "</row>")?;
    for (n, label, value) in [
        (2, "Наименование Пользователя", h.user.as_str()),
        (3, "Наименование СМИ", h.station.as_str()),
        (4, "Договор №", h.number.as_str()),
        (
            5,
            "Отчетный период",
            &format!("с {} по {}", date(&q.from), date(&q.until)),
        ),
        (
            6,
            "Вид отчета",
            if ads {
                "Музыка в рекламе"
            } else {
                "Основной отчет"
            },
        ),
    ] {
        write!(w, r#"<row r="{n}" ht="24" customHeight="1">"#)?;
        cell(w, &format!("A{n}"), label, 4)?;
        cell(w, &format!("B{n}"), value, 6)?;
        if n == 4 {
            cell(w, "E4", "от", 4)?;
            cell(w, "F4", &date(&h.date), 6)?;
        }
        write!(w, "</row>")?;
    }
    write!(w, r#"<row r="7" ht="48" customHeight="1">"#)?;
    let headings: &[&str] = if ads {
        &[
            "Название рекламного ролика",
            "Название версии рекламного ролика",
            "Название музыкального произведения",
            "ФИО авторов",
            "Длительность звучания",
            "Количество исполнений",
            "Общий хронометраж (гр.5 × гр.6)",
        ]
    } else {
        &[
            "Название произведения",
            "Название фонограммы",
            "Автор музыки",
            "Автор текста",
            "Жанр",
            "Исполнитель (ФИО или название коллектива)",
            "Изготовитель фонограммы",
            "Кол-во исп-й",
            "Длит. звучания (чч:мм:сс)",
            "Общий хронометраж (гр.8 х гр.9)",
        ]
    };
    for (i, label) in headings.iter().enumerate() {
        cell(w, &format!("{}7", (65 + i as u8) as char), label, 1)?;
    }
    write!(w, r#"</row><row r="8">"#)?;
    for i in 1..=headings.len() {
        write!(w, r#"<c s="4"><v>{i}</v></c>"#)?;
    }
    write!(w, "</row>")?;
    let mut total = 0i64;
    for (i, row) in rows.iter().enumerate() {
        let n = i + 9;
        let height = (row
            .fields
            .iter()
            .map(|s| s.chars().count())
            .max()
            .unwrap_or(0)
            .div_ceil(22)
            * 16)
            .clamp(28, 220);
        write!(w, r#"<row r="{n}" ht="{height}" customHeight="1">"#)?;
        for (j, v) in row.fields.iter().take(if ads { 4 } else { 7 }).enumerate() {
            cell(
                w,
                &format!("{}{n}", (65 + j as u8) as char),
                v,
                if i % 2 == 0 { 6 } else { 4 },
            )?;
        }

        let d = row.seconds as f64 / 86400.;
        total += row.count * row.seconds;
        if ads {
            write!(
                w,
                r#"<c r="E{n}" s="3"><v>{d}</v></c><c r="F{n}"><v>{}</v></c><c r="G{n}" s="3"><f>E{n}*F{n}</f><v>{}</v></c></row>"#,
                row.count,
                d * row.count as f64
            )?;
            continue;
        }
        write!(
            w,
            r#"<c r="H{n}"><v>{}</v></c><c r="I{n}" s="3"><v>{d}</v></c><c r="J{n}" s="3"><f>H{n}*I{n}</f><v>{}</v></c></row>"#,
            row.count,
            d * row.count as f64
        )?;
    }
    let n = rows.len() + 9;
    write!(w, r#"<row r="{n}" ht="25" customHeight="1">"#)?;
    cell(
        w,
        &format!("A{n}"),
        "Итого общий хронометраж Произведений/Фонограмм за Отчетный период",
        1,
    )?;
    let formula = if rows.is_empty() {
        "0".into()
    } else {
        format!("SUM({last}9:{last}{})", n - 1)
    };
    write!(
        w,
        r#"<c r="{last}{n}" s="3"><f>{formula}</f><v>{}</v></c></row>"#,
        total as f64 / 86400.
    )?;
    let sign = n + 2;
    write!(w, r#"<row r="{sign}">"#)?;
    cell(w, &format!("A{sign}"), "Дата __________________", 0)?;
    cell(
        w,
        &format!("C{sign}"),
        "Пользователь ____________________ / ____________________   Печать, подпись, фамилия и инициалы",
        0,
    )?;
    write!(
        w,
        r#"</row></sheetData><mergeCells count="8"><mergeCell ref="A1:{last}1"/><mergeCell ref="B2:{last}2"/><mergeCell ref="B3:{last}3"/><mergeCell ref="B4:D4"/><mergeCell ref="B5:{last}5"/><mergeCell ref="B6:{last}6"/><mergeCell ref="A{n}:{before}{n}"/><mergeCell ref="C{sign}:{last}{sign}"/></mergeCells><pageMargins left="0.3" right="0.3" top="0.5" bottom="0.5" header="0.2" footer="0.2"/><pageSetup orientation="landscape" paperSize="9" fitToWidth="1" fitToHeight="0"/></worksheet>"#
    )?;
    Ok(())
}
pub(super) fn make(file: &mut File, q: &Quarter, h: &Details, rows: &[Row]) -> Result<()> {
    let mut out = std::io::BufWriter::new(file.try_clone()?);
    let mut central = Vec::new();
    for (name, data) in [
        ("[Content_Types].xml", TYPES),
        ("_rels/.rels", ROOT),
        ("xl/workbook.xml", BOOK),
        ("xl/_rels/workbook.xml.rels", REL),
        ("xl/styles.xml", STYLE),
        ("xl/worksheets/sheet1.xml", ""),
    ] {
        let pos = u32::try_from(out.stream_position()?)?;
        let mut hdr = vec![20, 0, 8, 0, 0, 0, 0, 0, 33, 0];
        hdr.extend([0u8; 12]);
        hdr.extend((name.len() as u16).to_le_bytes());
        hdr.extend([0u8; 2]);
        out.write_all(&[80, 75, 3, 4])?;
        out.write_all(&hdr)?;
        out.write_all(name.as_bytes())?;
        let mut e = Entry {
            out: &mut out,
            crc: u32::MAX,
            len: 0,
        };
        if data.is_empty() {
            sheet(&mut e, q, h, rows)?;
        } else {
            e.write_all(data.as_bytes())?;
        }
        hdr[10..14].copy_from_slice(&(!e.crc).to_le_bytes());
        hdr[14..18].copy_from_slice(&e.len.to_le_bytes());
        hdr[18..22].copy_from_slice(&e.len.to_le_bytes());
        out.write_all(&[80, 75, 7, 8])?;
        out.write_all(&hdr[10..22])?;
        central.extend([80, 75, 1, 2, 20, 0]);
        central.extend(hdr);
        central.extend([0; 10]);
        central.extend(pos.to_le_bytes());
        central.extend(name.as_bytes());
    }
    let offset = u32::try_from(out.stream_position()?)?;
    out.write_all(&central)?;
    out.write_all(&[80, 75, 5, 6, 0, 0, 0, 0, 6, 0, 6, 0])?;
    out.write_all(&(central.len() as u32).to_le_bytes())?;
    out.write_all(&offset.to_le_bytes())?;
    out.write_all(&[0, 0])?;
    out.flush()?;
    Ok(())
}
