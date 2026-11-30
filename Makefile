sysaudio: sysaudio.swift
	swiftc -O $< -o $@

.PHONY: clean
clean:
	rm -f sysaudio
