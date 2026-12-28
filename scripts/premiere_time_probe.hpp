#pragma once

#include <ostream>

namespace premiere_probe {

template <typename Suite>
void capture(Suite& suite, PF_ProgPtr effect, csSDK_uint32 layer, PrTime sequenceTicks,
             std::ostream& output) {
    for (bool soundOrigin : {false, true}) {
        PrTime mediaTicks{}, period{};
        PF_TimeDisplay display{};
        const auto status = suite.GetSourceTrackCurrentMediaTimeInfo(
            effect, layer, soundOrigin, sequenceTicks, &mediaTicks, &period, &display);
        output << "media," << layer << ',' << sequenceTicks << ',' << soundOrigin << ",,,"
               << status << ',' << mediaTicks << ',' << period << '\n';
    }
    for (bool transform : {false, true}) {
        for (bool offset : {false, true}) {
            A_long frame{};
            const auto status = suite.GetSourceTrackMediaTimecode2(
                effect, layer, transform, offset, sequenceTicks, &frame);
            output << "timecode," << layer << ',' << sequenceTicks << ",," << transform << ','
                   << offset << ',' << status << ',' << frame << ",\n";
        }
    }
}

}
