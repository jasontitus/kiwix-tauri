// Build from the peer-go module at the revision recorded in docs/LOCALSWARM.md.
// Only the test driver is local: wire, TLS, authentication and I/O are upstream.
package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"strconv"
	"strings"
	"time"

	localswarm "github.com/jasontitus/localswarm/peer-go"
)

func run() error {
	args := os.Args[1:]
	if len(args) != 2 && len(args) != 4 {
		return errors.New("expected seed FILE or fetch PORT SWARM DIRECTORY")
	}
	input := bufio.NewReader(os.Stdin)
	line, err := input.ReadString('\n')
	if err != nil {
		return err
	}
	code := strings.TrimSuffix(line, "\n")
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	switch args[0] {
	case "seed":
		if len(args) != 2 {
			return errors.New("expected one source file")
		}
		s, err := localswarm.NewSeeder(args[1])
		if err != nil {
			return err
		}
		defer s.Close()
		if err := s.SetPIN(code); err != nil {
			return err
		}
		port, err := s.Listen("127.0.0.1:0")
		if err != nil {
			return err
		}
		fmt.Printf("%d %s\n", port, s.Manifest().SwarmID)
		go func() { _, _ = io.Copy(io.Discard, input); cancel() }()
		err = s.Accept(ctx)
		if errors.Is(ctx.Err(), context.Canceled) {
			return nil
		}
		return err
	case "fetch":
		if len(args) != 4 {
			return errors.New("expected port, swarm id and destination")
		}
		port, err := strconv.Atoi(args[1])
		if err != nil {
			return err
		}
		_, err = localswarm.Fetch(ctx, "127.0.0.1", port, args[2], code, args[3], nil)
		return err
	default:
		return errors.New("unknown operation")
	}
}

func main() {
	if err := run(); errors.Is(err, localswarm.ErrWrongPIN) {
		os.Exit(3) // Let the test distinguish authentication rejection from transport failure.
	} else if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
