"use strict";

async function capture(ppro, sequence, parameter, interval, directory, width, height, version) {
    if (!version || !directory || interval.clock !== "forward") {
        throw new Error("Select a forward interval, empty export directory and Premiere build");
    }
    const rows = [];
    const folder = directory.replace(/[\\/]$/, "") + "/";
    const seen = new Set();
    for (const sample of [...interval.frames, ...interval.landmarks]) {
        if (!sample.probe || seen.has(sample.ticks)) continue;
        seen.add(sample.ticks);
        const time = ppro.TickTime.createWithTicks(sample.ticks);
        const row = {id: interval.id, ticks: sample.ticks, premiere_version: version};
        if (parameter) {
            try {
                row.raw_parameter = (await parameter.getValueAtTime(time)).value;
            } catch (error) {
                row.parameter_error = String(error);
            }
        }
        if (/^\d+$/.test(sample.frame)) {
            const filename = `${folder}probe-${interval.parameter}-${interval.key}-${sample.ticks}.png`;
            const exported = await ppro.Exporter.exportSequenceFrame(sequence, time, filename, folder, width, height);
            if (!exported) throw new Error(`Frame export failed at ${sample.ticks}`);
            row.image = filename;
        }
        rows.push(row);
    }
    return rows;
}

module.exports = {capture};
