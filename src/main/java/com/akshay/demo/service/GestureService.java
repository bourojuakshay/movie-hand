package com.akshay.demo.service;

import org.springframework.stereotype.Service;
import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.util.concurrent.atomic.AtomicReference;

@Service
public class GestureService {

    private Process pythonProcess = null;
    private Thread logThread = null;

    /** The latest gesture keyword emitted by the Python engine. */
    private final AtomicReference<String> currentGesture = new AtomicReference<>("idle");

    public synchronized void start() {
        if (isRunning())
            return;
        currentGesture.set("idle");
        try {
            String projectRoot = System.getProperty("user.dir");
            String scriptPath = projectRoot + File.separator + "gesture_engine.py";

            ProcessBuilder pb = new ProcessBuilder("python3", scriptPath);
            pb.directory(new File(projectRoot));
            pb.redirectErrorStream(true);

            pythonProcess = pb.start();

            logThread = new Thread(() -> {
                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(pythonProcess.getInputStream()))) {
                    String line;
                    while ((line = reader.readLine()) != null) {
                        System.out.println("[Python] " + line);
                        // Parse gesture from lines like: [gesture] Detected: mouse_move → Move (...)
                        parseGesture(line);
                    }
                } catch (Exception e) {
                    System.out.println("[GestureService] Log reader stopped: " + e.getMessage());
                }
            }, "python-log-reader");
            logThread.setDaemon(true);
            logThread.start();

            System.out.println("[GestureService] Python engine launched: " + scriptPath);

        } catch (Exception e) {
            System.err.println("[GestureService] Failed to start: " + e.getMessage());
            pythonProcess = null;
        }
    }

    private void parseGesture(String line) {
        // Matches lines like: [gesture] ✋ Idle → –
        // or: [gesture] ☝️ Mouse Move → Move (123, 456)
        if (!line.contains("[gesture]"))
            return;

        String[] gestureKeywords = {
                "mouse_move", "left_click", "right_click",
                "vol_up", "vol_down", "idle", "no_hands"
        };
        // Also detect from the label text in the log
        String lower = line.toLowerCase();
        if (lower.contains("moving cursor") || lower.contains("mouse move"))
            currentGesture.set("mouse_move");
        else if (lower.contains("left click"))
            currentGesture.set("left_click");
        else if (lower.contains("right click"))
            currentGesture.set("right_click");
        else if (lower.contains("volume up"))
            currentGesture.set("vol_up");
        else if (lower.contains("volume down"))
            currentGesture.set("vol_down");
        else if (lower.contains("idle") || lower.contains("no action"))
            currentGesture.set("idle");
        else if (lower.contains("no hand"))
            currentGesture.set("no_hands");
    }

    public synchronized void stop() {
        if (pythonProcess != null && pythonProcess.isAlive()) {
            pythonProcess.destroy();
            System.out.println("[GestureService] Python engine stopped.");
        }
        pythonProcess = null;
        currentGesture.set("idle");
    }

    public synchronized boolean isRunning() {
        return pythonProcess != null && pythonProcess.isAlive();
    }

    public String getCurrentGesture() {
        return currentGesture.get();
    }
}
