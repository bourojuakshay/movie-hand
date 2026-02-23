package com.akshay.demo.model;

public class GestureStatus {

    private boolean running;
    private String message;

    public GestureStatus(boolean running, String message) {
        this.running = running;
        this.message = message;
    }

    public boolean isRunning() {
        return running;
    }

    public String getMessage() {
        return message;
    }
}