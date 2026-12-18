// SPDX-License-Identifier: GPL-3.0-or-later
// AngeVoice's private ZipVoice binding. Keep the GIL across the entire voice switch.
#include <espeak-ng/speak_lib.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>
#include "phonemize.hpp"

PYBIND11_MODULE(_zipvoice, m) {
    m.def("phonemize", [](std::string text, std::string voice, std::string data) {
        static std::once_flag initialized;
        std::call_once(initialized, [&] {
            if (espeak_Initialize(AUDIO_OUTPUT_SYNCHRONOUS, 0, data.c_str(), 0) < 0) {
                throw std::runtime_error("Cannot initialize ZipVoice eSpeak NG");
            }
        });
        piper::eSpeakPhonemeConfig config;
        config.voice = voice;
        std::vector<std::vector<piper::Phoneme>> result;
        piper::phonemize_eSpeak(text, config, result);
        return result;
    });
}
