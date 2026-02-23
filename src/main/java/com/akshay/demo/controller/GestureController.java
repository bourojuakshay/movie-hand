package com.akshay.demo.controller;

import com.akshay.demo.model.GestureStatus;
import com.akshay.demo.service.GestureService;
import org.springframework.web.bind.annotation.*;
import java.util.Map;

@RestController
@RequestMapping("/gesture")
@CrossOrigin
public class GestureController {

    private final GestureService gestureService;

    public GestureController(GestureService gestureService) {
        this.gestureService = gestureService;
    }

    @GetMapping("/start")
    public GestureStatus start() {
        gestureService.start();
        return new GestureStatus(true, "Gesture detection started");
    }

    @GetMapping("/stop")
    public GestureStatus stop() {
        gestureService.stop();
        return new GestureStatus(false, "Gesture detection stopped");
    }

    @GetMapping("/status")
    public GestureStatus status() {
        return new GestureStatus(
                gestureService.isRunning(),
                gestureService.isRunning() ? "Running" : "Stopped");
    }

    /**
     * Returns the current detected gesture keyword for the Netflix UI to react to.
     */
    @GetMapping("/current")
    public Map<String, String> current() {
        return Map.of(
                "gesture", gestureService.getCurrentGesture(),
                "running", String.valueOf(gestureService.isRunning()));
    }
}